"""Fetch only referenced job outputs. Return authenticated data to the originating client."""
import os,sys,subprocess,re,json,time,base64,hashlib
from pathlib import Path
from nacl.secret import SecretBox
root=Path(os.environ['RUNNER_TEMP'])/'run-private'
if not (root/'.config').is_file():sys.exit(0)
cfg=json.loads((root/'.config').read_text())
api='repos/'+os.environ['GITHUB_REPOSITORY']+'/'
rid=os.environ["GITHUB_RUN_ID"]+'-'+os.environ["GITHUB_RUN_ATTEMPT"]
task=os.environ['QA_TASK']
target=api+'contents/qa-exchange/'+rid+'/'+task+'-'
def gh(*args,data=None):
    for i in range(5):
        q=subprocess.run(['gh','api',*args],input=data,capture_output=True,timeout=140)
        if q.returncode==0:return q.stdout
        time.sleep(2**i)
    raise RuntimeError("QA transport error")
def fetch():
    for group in cfg.get('captures',[]):
        box=SecretBox(bytes.fromhex(group['decrypt']))
        for file in group["files"]:
            assert re.fullmatch('[a-z0-9_-]+[.][a-z0-9]+',file['path'])
            with (root/file["path"]).open('wb') as out:
                for sha in file['parts']:
                    assert re.fullmatch('[0-9a-f]{40}',sha)
                    b=gh(api+'git/blobs/'+sha,'-H','Accept: application/vnd.github.raw+json')
                    out.write(box.decrypt(b))
def send():
    box=SecretBox(bytes.fromhex(cfg['output']))
    def put(name,b):
        data=dict(branch=os.environ['GITHUB_REF_NAME'],message='Encrypted QA result '+task+' '+name,
                  content=base64.b64encode(bytes(box.encrypt(b))).decode())
        gh('-X','PUT',target+name+'.bin','--input','-',data=json.dumps(data).encode())
    results=[]
    for i,f in enumerate(sorted((root/'output').glob('*'))):
        if not f.is_file() or f.is_symlink():continue
        assert re.fullmatch('[a-zA-Z0-9._-]+',f.name)
        blob=f.read_bytes()
        assert 0<len(blob)<=45000000
        chunks=[]
        for start in range(0,len(blob),3000000):
            slug='data%02d_%02d'%(i,len(chunks))
            put(slug,blob[start:start+3000000])
            chunks.append(slug)
        results.append(dict(path=f.name,chunks=chunks,sha256=hashlib.sha256(blob).hexdigest(),size=len(blob)))
    put("inventory",json.dumps(results).encode())
    print("METRIC archive",json.dumps(dict(files=len(results),bytes=sum(r["size"] for r in results))))
if sys.argv[1]=="fetch":fetch()
elif sys.argv[1]=="send":send()
