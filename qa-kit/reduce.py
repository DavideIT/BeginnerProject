"""Compress only views of existing public QA logs. Never evaluate success on a shortened stream."""
from pathlib import Path
import json, os, re, subprocess, sys, time
import tiktoken
from headroom import compress

enc=tiktoken.get_encoding("o200k_base")
def count(s):
    return len(enc.encode_ordinary(s))
def rtk(s):
    return subprocess.run(["rtk","log"],input=s,text=True,capture_output=True,check=True,timeout=40).stdout
def headroom(s):
    result=compress([{"role":"user","content":"Find all QA failures and their causes."},
                     {"role":"tool","tool_call_id":"logs","content":s}], model="gpt-4o")
    return next(m["content"] for m in result.messages if m["role"]=="tool")
def important(line):
    return re.search(r'\b(?:METRIC|STAGE|REDUCED)\s|##\[(?:error|warning)\]|\b(?:fail(?:ed|ure|ures)?|error|exception|assertionerror|traceback|timeout|fatal|ssim|mismatch)\b',line,re.I)
def view(s):
    kept,body=[],[]
    for line in s.splitlines(keepends=True):
        (kept if important(line) else body).append(line)
    tail=''.join(body)
    fixed=''.join(kept)
    candidates={'raw':s}
    if tail.strip():
        first=rtk(tail)
        for k,x in [('rtk',first),('headroom',headroom(tail)),('both',headroom(first))]:
            if isinstance(x,str) and x.strip():
                candidates[k]=fixed+'\n'+x
    sizes={k:count(x) for k,x in candidates.items()}
    key=min(sizes,key=sizes.get)
    chosen=candidates[key]
    assert all(line in chosen for line in kept) and sizes[key]<=sizes['raw']
    return chosen,dict(tokens=sizes,selected=key,after=sizes[key],protected=len(kept))
if __name__=="__main__":
    assert important("##[error]bad") and important("METRIC ok") and important("test failed")
    assert view("METRIC ok\n##[error]bad")[0]=="METRIC ok\n##[error]bad"
    for arg in sys.argv[1:]:
        src=Path(arg)
        raw=src.read_text(errors="replace")
        start=time.monotonic()
        short,stats=view(raw)
        src.with_suffix('.compact').write_text(short)
        stats.update(job=int(src.stem),ms=round(1000*(time.monotonic()-start)))
        print("REDUCED",json.dumps(stats,separators=(',',':')))
        with open(os.environ.get("GITHUB_STEP_SUMMARY",os.devnull),"a") as out:
            print(f"- Job {src.stem} · {stats['tokens']['raw']} → {stats['after']} tokens · {stats['selected']} · {stats['protected']} protected lines",file=out)
