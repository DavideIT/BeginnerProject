"""A job owns a fresh public key. Nothing from the input directory goes to Actions cache."""
from pathlib import Path, PurePosixPath
import os, json, time, subprocess, base64, sys, re, concurrent.futures
from nacl.public import Box, PrivateKey, PublicKey
from nacl.secret import SecretBox

E = os.environ
rid = E["GITHUB_RUN_ID"] + "-" + E["GITHUB_RUN_ATTEMPT"]
task = E["QA_TASK"]
assert re.fullmatch(r"[a-z0-9_-]{1,40}", task)
api = "repos/" + E["GITHUB_REPOSITORY"] + "/"
root = Path(E["RUNNER_TEMP"]) / "run-private"
key = root / ".key"
os.umask(0o077)

def read(path):
    r = subprocess.run(["gh","api",api+path,"-H","Accept: application/vnd.github.raw+json"],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,timeout=60)
    if r.returncode:
        raise IOError("input pending")
    return r.stdout

def announce():
    root.mkdir(mode=0o700)
    sk = PrivateKey.generate()
    key.write_bytes(sk.encode())
    (root/"public.txt").write_text(sk.public_key.encode().hex())
    with open(E["GITHUB_OUTPUT"],"a") as out:
        print("key="+sk.public_key.encode().hex(),file=out)

def receive():
    start = time.monotonic()
    sk = PrivateKey(key.read_bytes())
    key.unlink()
    path = f"contents/qa-exchange/{rid}/{task}.txt?ref="+E["GITHUB_REF_NAME"]
    for _ in range(150):
        try:
            raw=read(path)
            break
        except (OSError,subprocess.TimeoutExpired):
            time.sleep(4)
    else:
        raise TimeoutError("No current job envelope")
    msg = json.loads(Box(sk,PublicKey(bytes.fromhex(E["QA_SENDER"]))).decrypt(base64.b64decode(raw)))
    assert (msg["rid"],msg["task"],msg["commit"]) == (rid,task,E["GITHUB_SHA"])
    box=SecretBox(bytes.fromhex(msg.pop("key")))
    items=msg.pop("files")
    assert len({i["path"] for i in items})==len(items)<=512
    assert sum(i["size"] for i in items)<=1_500_000_000
    def load(i):
        p=PurePosixPath(i["path"])
        assert not p.is_absolute() and ".." not in p.parts and all(x[0]!="." for x in p.parts)
        assert re.fullmatch("[0-9a-f]{40}",i["sha"])
        for attempt in range(5):
            try:
                raw=read("git/blobs/"+i["sha"])
                if len(raw)!=i["size"]+16:
                    raw=base64.b64decode(json.loads(raw)["content"])
                body=box.decrypt(raw,bytes.fromhex(i["nonce"]))
                assert len(body)==i["size"]
                (root/p).parent.mkdir(exist_ok=True,parents=True)
                (root/p).write_bytes(body)
                return
            except (OSError,ValueError,subprocess.TimeoutExpired):
                if attempt==4: raise
                time.sleep(2**attempt)
    ready=time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        list(pool.map(load,items))
    (root/".config").write_text(json.dumps(msg["config"]))
    print("STAGE",json.dumps(dict(files=len(items),bytes=sum(i["size"] for i in items),
          wait_s=round(ready-start,2),fetch_s=round(time.monotonic()-ready,2))))

if __name__=="__main__":
    {"announce":announce,"receive":receive}[sys.argv[1]]()
