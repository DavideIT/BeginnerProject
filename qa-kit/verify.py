"""Fast path. Invoke the benchmark separately when changing a comparator or adapter."""
from bench import cfg,run,timed,ui,parallel,log,digest,compact,hashbytes,index
from vision import batch,quality,audio
from planner import Cache
from pathlib import Path
import platform,json,os,tempfile,time
def validate():
    t=time.perf_counter()
    run(["python3",cfg["build"]])
    html=Path(cfg["html"])
    if cfg.get("html_hash") and hashbytes(html.read_bytes())!=cfg["html_hash"]:
        raise ValueError("unexpected build")
    runtime={"node":run(["node","--version"]).decode().strip(),"os":platform.platform(),
             "version":cfg.get("version","1"),"config":cfg}
    logic=Cache(Path(".run-cache"),"logic",dict(runtime,kit=digest([__file__])))
    visual=Cache(Path(".run-cache"),"vision",dict(runtime,kit=digest([Path(__file__).with_name("vision.py")]),
                 tool=run(["ffmpeg","-version"]).splitlines()[0].decode()))
    ranges=[]
    for i,g in enumerate(cfg["games"]):
        n=g["cases"];step=(n+g["shards"]-1)//g["shards"]
        ranges.extend((i,a,min(a+step,n)) for a in range(0,n,step))
    def process(job):
        i,a,b=job
        g=cfg["games"][i]
        with tempfile.TemporaryDirectory() as d:
            selector=Path(d)/"selector"
            selector.write_text(compact(job))
            def execute():
                out=Path(d)/"case.json"
                run(["node",cfg["logic"][1],str(html),g["mode"],str(a),str(b),str(out)])
                v=json.loads(out.read_bytes())
                if len(v)!=b-a or not all(row[1] for row in v):raise ValueError("logical failure")
                return v
            return i,logic.call([selector,html,cfg["logic"][1]],execute,force=cfg.get("full",False))
    def sweep():
        values=[[] for g in cfg["games"]]
        for i,v in parallel(process,ranges):values[i].extend(v)
        for g,v in zip(cfg["games"],values):
            assert len(v)==g["cases"]==len(set(x[0] for x in v))
            if g.get("expected_hash") and hashbytes(compact(v).encode())!=g["expected_hash"]:
                raise ValueError("logical result changed")
        return [len(v) for v in values]
    v,elapsed=timed(sweep)
    log("cases",dict(count=v,seconds=elapsed,shards=len(ranges),hits=logic.hits))
    if cfg.get("exercise_cache"):
        w,warm=timed(sweep)
        assert v==w and logic.hits==len(ranges)
        log("cache_logic",dict(hits=logic.hits,seconds=warm,executed=0))
    u,duration=timed(lambda:ui(True,Path("candidate")))
    log("ui",dict(won_undo=len(u),seconds=duration))
    refs=[g["images"] for g in cfg["games"]]
    measured=visual.call([p for pair in refs for p in pair],lambda:batch(refs,cfg["roi"]),force=cfg.get("full",False))
    for g,pair in zip(cfg["games"],measured):
        if any(abs(a-b)>1e-5 for a,b in zip(g["resume"],pair)):raise ValueError("reference mismatch")
    log("resume",dict(ssim=measured,source="archived",cache_hits=visual.hits))
    if cfg.get("javascript"):index()
    log("fast",dict(seconds=round(time.perf_counter()-t,3)))
if __name__=="__main__":validate()
