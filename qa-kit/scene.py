"""Compare authenticated app stills to fresh browser frames, without grading mismatched content."""
from pathlib import Path
import json,hashlib,time,subprocess
from vision import batch
cfg=json.loads(Path(".config").read_text())
def run(*args):
    return subprocess.run(list(args),capture_output=True,timeout=240,check=True)
def main():
    start=time.monotonic()
    run("python3",cfg["build"])
    assert hashlib.file_digest(open(cfg["html"],"rb"),"sha256").hexdigest()==cfg["html_hash"]
    run("node",cfg["scene_adapter"],cfg["html"])
    rows=json.loads(Path("frames.json").read_text())
    assert len(rows)>0 and len(rows)<=60
    # The adapter's schema is numerical. Never echo file names or UI text.
    pairs=[(cfg["references"][r["ref"]],str(i)+".png") for i,r in enumerate(rows)]
    scores=batch(pairs,cfg["roi"])
    for i,(r,pair) in enumerate(zip(rows,scores)):
        values=r["diagnostics"]
        assert len(values)<=32 and all(type(v) in (bool,int) for v in values)
        print("METRIC", "frame"+str(i), json.dumps(dict(ref=int(r["ref"]),ssim=pair,diagnostics=values,aligned=False),separators=(",",":")))
    print("METRIC summary",json.dumps(dict(cases=len(pairs),wall_s=round(time.monotonic()-start,3))))
if __name__=="__main__":main()
