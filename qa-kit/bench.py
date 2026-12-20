"""Replay and differential validation. Only aggregate values reach public logs."""
import subprocess,sys,os,json,hashlib,time,statistics,concurrent.futures,shutil,platform
from pathlib import Path
from vision import old,batch,quality,audio,perceptual,evaluate,changed
from PIL import Image
T=time.perf_counter
cfg=json.loads(Path(".config").read_text())
def compact(x):return json.dumps(x,separators=(",",":"),sort_keys=True)
def log(k,x):print("METRIC",k,compact(x),flush=True)
def hashbytes(b):return hashlib.sha256(b).hexdigest()
def digest(files):
    return hashbytes(compact([(str(f),hashbytes(Path(f).read_bytes())) for f in files]).encode())
def run(args,timeout=420):
    r=subprocess.run(args,capture_output=True,timeout=timeout)
    if r.returncode:
        # Keep game code, screenshots and untrusted error messages off the public log.
        sig=hashbytes(r.stderr)[:12]
        e=r.stderr.decode(errors="replace")
        import re
        tag=re.search(r"(?:TypeError|ReferenceError|SyntaxError|TimeoutError|Error|AssertionError)(?:\: [a-zA-Z. ]{0,55})?",e)
        raise RuntimeError([Path(args[0]).name,r.returncode,sig,tag[0] if tag else "private"])
    return r.stdout
def parallel(fn,items,n=4):
    with concurrent.futures.ThreadPoolExecutor(n) as pool:
        return list(pool.map(fn,items))
def timed(fn):
    start=T();out=fn()
    return out,round(T()-start,4)
def ui(fast,root):
    run(["node",cfg["ui"][int(fast)]],240)
    shutil.move("e2e",root)
    d=json.loads((root/"result.json").read_text())
    rows=d["results"]
    assert not d["errors"] and len(rows)==cfg["ui_count"]
    assert len({tuple(x[:2]) for x in rows})==len(rows) and all(x[2] and x[3] for x in rows)
    return sorted(rows)
def browser():
    legacy=[];quick=[]
    for i in range(cfg.get("rounds",3)):
        for mode in ([0,1] if i%2==0 else [1,0]):
            dest=Path(f"ui-{i}-{mode}")
            result,elapsed=timed(lambda:ui(mode,dest))
            if i==0 and mode==0:baseline=result
            assert baseline==result
            (quick if mode else legacy).append(elapsed)
            if i==0:log("ui-progress",dict(mode=mode,seconds=elapsed,count=len(result)))
    names=sorted(p.name for p in Path("ui-0-0").glob("*.png"))
    assert len(names)==len(result)
    pairs=[(Path("ui-0-0")/n,Path("ui-0-1")/n) for n in names]
    scores=batch(pairs,cfg["ui_roi"])
    log("ui",dict(before=legacy,after=quick,count=len(result),same_ids=True,minimum=list(map(min,zip(*scores))),
      different=sum(x!=1 or y!=1 for x,y in scores),below=sum(min(row)<=.95 for row in scores),
      by_game=[sum(r[0]==i for r in result) for i in range(len(cfg["games"]))]))
    if min(map(min,scores))<=.95:raise AssertionError("UI regression")

def logic():
    jobs=cfg["games"]
    def full(g):
        run(["node",cfg["logic"][0],cfg["html"],g["mode"]])
        return json.loads(Path(g["mode"]+".json").read_bytes())
    original,ts=timed(lambda:[full(g) for g in jobs])
    log("logic-before",dict(seconds=ts,rows=list(map(len,original))))
    ranges=[]
    for i,g in enumerate(jobs):
        n=g["cases"];step=(n+g["shards"]-1)//g["shards"]
        for a in range(0,n,step):ranges.append((i,a,min(a+step,n)))
    def one(j):
        i,a,b=j
        target=f"part-{i}-{a}.json"
        run(["node",cfg["logic"][1],cfg["html"],jobs[i]["mode"],str(a),str(b),target])
        vals=json.loads(Path(target).read_bytes())
        assert len(vals)==b-a
        return i,vals
    parts,tp=timed(lambda:parallel(one,ranges))
    after=[[] for g in jobs]
    for i,vals in parts:after[i].extend(vals)
    assert original==after and [len(v) for v in after]==[g["cases"] for g in jobs]
    summary=[]
    for g,v in zip(jobs,after):
        assert len(set(x[0] for x in v))==len(v)
        errors=[x[0] for x in v if not x[1]]
        summary.append({"game":g["mode"],"cases":len(v),"failed":len(errors),"sample":errors[:8],
                        "sha256":hashbytes(compact(v).encode())})
    log("logic",dict(before=ts,after=tp,coverage=summary,identical=True))
    assert not any(x["failed"] for x in summary)
    # Count precisely the two report strings produced by these same executions.
    import tiktoken
    enc=tiktoken.get_encoding("o200k_base")
    tokens=lambda x:len(enc.encode_ordinary(compact(x)))
    log("tokens",dict(encoding="o200k_base",before=tokens(original),after=tokens(summary),
                      unit="serialized_logic_results",raw_bytes=len(compact(original)),compact_bytes=len(compact(summary))))
    return summary

def visual():
    refs=[tuple(g["images"]) for g in cfg["games"]]
    roi=cfg["roi"]
    a=[];b=[]
    for i in range(5):
        seq=[(old,a),(batch,b)]
        if i%2:seq.reverse()
        for fn,times in seq:
            score,elapsed=timed(lambda:fn(refs,roi));times.append(elapsed)
            if not i and fn is old:baseline=score
            assert score==baseline
    expected=[tuple(g["resume"]) for g in cfg["games"]]
    assert all(abs(u-v)<.00001 for p,q in zip(score,expected) for u,v in zip(p,q))
    for src,ref in refs:
        assert evaluate(src,ref,roi)["status"]=="unmatched"
    out=dict(before=a,after=b,ssim=score,exact=baseline==score,diffs=[changed(*pair) for pair in refs],
             pcm=[audio(g["av"]) for g in cfg["games"]])
    log("resume",out)
    Image.new("RGB",(720,1280)).save("blank.png")
    assert evaluate("blank.png","blank.png",roi,aligned=True)["status"]=="invalid"
    assert evaluate(*refs[0],roi,aligned=True)["status"]=="pass"
    assert evaluate(refs[0][0],refs[1][0],roi,aligned=True)["status"]=="review"
    log("controls",{"blank":"rejected","wrong_scene":"unmatched","different":"review","resume":"pass"})
    return out

def incremental():
    from planner import Cache
    data=[Path(f) for g in cfg["games"] for f in g["images"]]
    cache=Cache(Path(".run-cache"),"ssim",{"roi":cfg["roi"],"ffmpeg":run(["ffmpeg","-version"]).splitlines()[0].decode(),
                                      "code":digest([Path(__file__).with_name("vision.py")])})
    pairs=list(zip(data[::2],data[1::2]))
    def replay():
        return [cache.call([a,b],lambda:batch([(a,b)],cfg["roi"])[0]) for a,b in pairs]
    first,cold=timed(replay)
    second,warm=timed(replay)
    assert all(list(a)==list(b) for a,b in zip(first,second)) and cache.hits==len(first)
    # Mutate a temporary copy by one pixel to prove content-based invalidation.
    a,b=pairs[0]
    im=Image.open(a).convert("RGB")
    im.putpixel((0,0),tuple(255-v for v in im.getpixel((0,0))))
    im.save("mutated.png")
    pairs[0]=(Path("mutated.png"),b)
    replay()
    assert cache.misses==len(first)+1 and cache.hits==2*len(first)-1
    log("cache",dict(cold=cold,warm=warm,hits_warm=len(first),changed_pairs=1,recomputed=1,reused=len(first)-1))

def index():
    result=run(["node",str(Path(__file__).with_name("index.cjs")),*cfg["javascript"]])
    Path(".symbols.json").write_bytes(result)
    log("index",{"symbols":len(json.loads(result)),"source_bytes":sum(Path(f).stat().st_size for f in cfg["javascript"]),"index_bytes":len(result)})

def deep():
    refs=[tuple(g["images"]) for g in cfg["games"]]
    log("lpips",{"model":"squeeze","resume":perceptual(refs)})

if __name__=="__main__":
    failed=[]
    start=T()
    run(["python3",cfg["build"]])
    assert digest([cfg["html"]])
    if cfg.get("html_hash"):assert hashbytes(Path(cfg["html"]).read_bytes())==cfg["html_hash"]
    for fn in (index,visual,incremental,browser,logic,deep):
        try:fn()
        except Exception as e:
            import traceback
            log("problem",dict(stage=fn.__name__,reason=type(e).__name__,line=traceback.extract_tb(e.__traceback__)[-1].lineno,code=str(e)[:120] if isinstance(e,RuntimeError) else None))
            if fn!=deep or cfg.get("require_lpips"):failed.append(fn.__name__)
    log("bench",dict(wall_s=round(T()-start,3),failed=failed))
    sys.exit(bool(failed))
