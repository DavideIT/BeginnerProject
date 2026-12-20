#!/usr/bin/env python3
"""Run from a trusted checkout. gh authenticates on the client only. Never copy a PAT into a manifest."""
from pathlib import Path
import argparse,sys,os,time,json,subprocess,re,hashlib,base64,secrets,concurrent.futures,shutil
from nacl.public import PrivateKey,PublicKey,Box
from nacl.secret import SecretBox
from nacl.utils import random
from planner import select

def gh(path,body=None):
    cmd=["gh","api",path]
    if body is not None:cmd+=["--method","POST" if path.endswith("/git/blobs") else "PUT","--input","-"]
    q=subprocess.run(cmd,input=json.dumps(body).encode() if body is not None else None,capture_output=True,timeout=140)
    if q.returncode:raise RuntimeError("GitHub request failed for "+path.split("?")[0])
    return json.loads(q.stdout)

def b64(b):return base64.b64encode(b).decode()
def serialize(x):return json.dumps(x,separators=(",",":")).encode()
def write(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_bytes(data)
class Session:
    def __init__(self,plan,checkout):
        self.plan=plan
        self.root=checkout.resolve()
        self.api="repos/"+plan["public"]+"/"
        self.ref=plan["branch"]
        assert re.fullmatch(r"[a-zA-Z0-9_./-]+",self.ref)
        assert re.fullmatch(r"[a-f0-9]{40}",plan["toolkit"])
        self.sign=PrivateKey.generate()
        self.cipher=SecretBox(random(32))
        self.known={}
        self.bytes=0

    def send(self,name):
        file=(self.root/name).resolve()
        if not file.is_relative_to(self.root) or not file.is_file():raise ValueError("outside project")
        data=file.read_bytes()
        key=hashlib.sha256(data).hexdigest()
        if key not in self.known:
            enc=self.cipher.encrypt(data)
            blob=gh(self.api+"git/blobs",dict(content=b64(enc.ciphertext),encoding="base64"))
            self.known[key]=dict(nonce=enc.nonce.hex(),sha=blob["sha"],size=len(data))
            self.bytes+=len(data)
        return dict(path=name,**self.known[key])

    def put(self,path,data,sha=None):
        body=dict(content=b64(data),message="QA run "+secrets.token_hex(4),branch=self.ref)
        if sha:body["sha"]=sha
        return gh(self.api+"contents/"+path,body)["commit"]["sha"]

    def submit(self,jobs):
        native=jobs[0]["role"]!="web"
        assert all((j["role"]!="web")==native for j in jobs)
        matrix=[]
        files={}
        for job in jobs:
            name=job["id"]
            assert re.fullmatch("[a-z0-9_-]{1,40}",name)
            assert job["host"] in ("ubuntu-24.04","ubuntu-24.04-arm")
            matrix.append({k:job[k] for k in ("id","role","host")})
            names=sorted({p.relative_to(self.root).as_posix() for pat in job["files"] for p in self.root.glob(pat) if p.is_file()})
            if not names or any(Path(n).name.startswith(".") for n in names):raise ValueError("invalid input selection")
            with concurrent.futures.ThreadPoolExecutor(3) as pool:
                files[name]=list(pool.map(self.send,names))
        suite="game-native" if native else "game-suite"
        path=".github/workflows/game-"+("native-launch" if native else "web")+".yml"
        target=self.plan["toolkit"]
        caller=f"""name: Game batch
on:
  push:
    branches: [{self.ref}]
    paths: [{path}]
permissions:
  contents: {'write' if native else 'read'}
jobs:
  verify:
    uses: {self.plan["public"]}/.github/workflows/{suite}.yml@{target}
    with:
      jobs: '{json.dumps(matrix)}'
      toolkit: {target}
      sender: {self.sign.public_key.encode().hex()}
# {secrets.token_hex(8)}
"""
        # Refuse to overwrite any unrelated file or release private input to an unexpected run.
        listing=gh(self.api+"contents/.github/workflows?ref="+self.ref)
        old=next((x for x in listing if x["path"]==path),None)
        if old:
            text=base64.b64decode(gh(self.api+"contents/"+path+"?ref="+self.ref)["content"])
            if not text.startswith((b"name: Game batch\n",b"name: Game web\n",b"name: Game native\n")):raise ValueError("unrecognized workflow")
        head=self.put(path,caller.encode(),old["sha"] if old else None)
        pending={x["id"]:x for x in jobs}
        bound={}
        end=time.monotonic()+2100
        while time.monotonic()<end:
            time.sleep(5)
            runs=gh(self.api+"actions/runs?event=push&head_sha="+head)["workflow_runs"]
            run=next((x for x in runs if x["head_sha"]==head and x["path"]==path and x["head_branch"]==self.ref),None)
            if not run:continue
            if run["run_attempt"]!=1:raise RuntimeError("new run required")
            rid=str(run["id"])+"-1"
            if pending:
                art=gh(self.api+"actions/runs/"+str(run["id"])+"/artifacts")["artifacts"]
                for name,job in list(pending.items()):
                    keys=[a["name"].split("-")[-1] for a in art if a["name"].startswith("key-"+name+"-")]
                    if len(keys)!=1:continue
                    config=dict(job["config"])
                    if native:
                        config.update(output=random(32).hex(),control=random(32).hex())
                        # Consent is never persisted as a default for a fresh run.
                        config["allow_welcome"]=bool(job.get("authorized_for_this_run",False))
                    msg=dict(config=config,files=files[name],key=self.cipher.encode().hex(),commit=head,task=name,rid=rid)
                    packet=Box(self.sign,PublicKey(bytes.fromhex(keys[0]))).encrypt(serialize(msg))
                    self.put(f"qa-exchange/{rid}/{name}.txt",b64(packet).encode())
                    bound[name]=config
                    del pending[name]
            if run["status"]=="completed":
                report={"url":run["html_url"],"outcome":run["conclusion"],"unbound":list(pending),"bytes":self.bytes}
                print(json.dumps(report))
                if native:self.download(rid,bound)
                return run["conclusion"]=="success"
        raise TimeoutError("GitHub run did not finish")

    def download(self,rid,bound):
        for item in gh(self.api+"contents/qa-exchange/"+rid+"?ref="+self.ref):
            for name,config in bound.items():
                filename=item["name"]
                if not filename.startswith(name+"-") or not filename.endswith(".bin"):continue
                raw=base64.b64decode(gh(self.api+"git/blobs/"+item["sha"])["content"])
                plain=SecretBox(bytes.fromhex(config["output"])).decrypt(raw)
                ext=".png" if plain.startswith(b"\x89PNG") else ".jpg" if plain.startswith(b"\xff\xd8") else ".mp4" if plain[4:8]==b"ftyp" else ".txt"
                write(Path("private-results")/rid/(filename[:-4]+ext),plain)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("plan",type=Path)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--changed",nargs="*",default=None)
    parser.add_argument("--only",nargs="+")
    parser.add_argument("--repeat",type=int,default=1)
    parser.add_argument("--accept-welcome",nargs="+",default=[])
    args=parser.parse_args()
    plan=json.loads(args.plan.read_text())
    ids=select(plan["jobs"],args.changed or [],args.changed is None)
    if args.only:ids=[i for i in ids if i in args.only]
    if not ids:raise ValueError("no jobs selected")
    session=Session(plan,args.root)
    os.umask(0o077)
    for i in range(args.repeat):
        session.bytes=0
        for native in (False,True):
            jobs=[j for j in plan["jobs"] if j["id"] in ids and (j["role"]!="web")==native]
            for j in jobs:j["authorized_for_this_run"]=j["id"] in args.accept_welcome
            if jobs and not session.submit(jobs):sys.exit(1)
if __name__=="__main__":main()
