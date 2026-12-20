"""Lossless first-stage filtering and a single FFmpeg graph for paired frames."""
from pathlib import Path
import math, json, os, re, subprocess, tempfile, time, hashlib
from PIL import Image,ImageStat,ImageChops

def quality(p):
    with Image.open(p) as im:
        light=im.convert("L")
        return {"size":im.size,"sd":round(ImageStat.Stat(light).stddev[0],3)}

def batch(pairs,roi):
    """Maintain pair ordering; reject frozen blank captures even on a cache hit."""
    if not pairs:return []
    x,y,w,h=roi
    dims=quality(pairs[0][0])["size"]
    if min(x,y)<0 or min(w,h)<16 or x+w>dims[0] or y+h>dims[1]:raise ValueError("ROI")
    with tempfile.TemporaryDirectory() as d:
        temp=Path(d)
        args=["ffmpeg","-v","error","-nostdin","-filter_complex_threads","1"]
        for i,(a,b) in enumerate(pairs):
            for src,c in ((a,"a"),(b,"b")):
                q=quality(src)
                if q["size"]!=dims or q["sd"]<3:raise ValueError("size mismatch or blank")
                (temp/f"{c}{i}.png").symlink_to(Path(src).resolve())
        for c in "ab":args+=["-framerate","10","-i",str(temp/(c+"%d.png"))]
        graph="".join(f"[{i}:v]format=yuv444p,split=2[{c}][{c}0];[{c}0]crop={w}:{h}:{x}:{y}[{c}1];" for i,c in enumerate("ab"))
        graph+=f"[a][b]ssim=stats_file={temp}/full[f];[a1][b1]ssim=stats_file={temp}/roi[r]"
        subprocess.run(args+["-filter_complex",graph,"-map","[f]","-map","[r]","-f","null","-"],check=True,timeout=90)
        scores=[]
        for tag in ("full","roi"):
            v=list(map(float,re.findall(r"All:([0-9.-]+)",(temp/tag).read_text())))
            if len(v)!=len(pairs) or not all(map(math.isfinite,v)):raise ValueError("incomplete or nonfinite SSIM")
            scores.append(v)
        return list(zip(*scores))

def old(pairs,roi):
    x,y,w,h=roi
    out=[]
    for a,b in pairs:
        row=[]
        for crop in ("",f",crop={w}:{h}:{x}:{y}"):
            graph=f"[0:v]format=yuv444p{crop}[a];[1:v]format=yuv444p{crop}[b];[a][b]ssim"
            log=subprocess.check_output(["ffmpeg","-nostdin","-v","info","-filter_complex_threads","1","-i",a,"-i",b,"-filter_complex",graph,"-frames:v","1","-f","null","-"],stderr=subprocess.STDOUT,timeout=30)
            row.append(float(re.search(rb"All:([-0-9.]+)",log)[1]))
        out.append(tuple(row))
    return out

def changed(a,b):
    with Image.open(a) as a, Image.open(b) as b:
        d=ImageChops.difference(a.convert("RGB"),b.convert("RGB")).convert("L")
        return d.point(lambda v: 255 if v>8 else 0).getbbox()

def perceptual(pairs):
    import torch, lpips
    import numpy as np
    torch.set_num_threads(2)
    model=lpips.LPIPS(net="squeeze",verbose=False).eval()
    def tensor(p):
        with Image.open(p) as im:
            t=im.convert("RGB")
            t.thumbnail((360,640))
            return torch.from_numpy(np.array(t)).permute(2,0,1).float().unsqueeze(0)/127.5-1
    with torch.inference_mode():
        return [round(float(model(tensor(a),tensor(b)).item()),6) for a,b in pairs]

def audio(p):
    import array
    raw=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-i",str(p),"-vn","-ac","1","-ar","16000","-f","s16le","-"])
    s=array.array("h",raw)
    return {"samples":len(s),"rms":round(math.sqrt(sum(x*x for x in s)/max(len(s),1))/32768,7),"peak":max(map(abs,s),default=0)}

def evaluate(reference,candidate,roi,*,aligned=False):
    if not aligned:return {"status":"unmatched"}
    try:
        full,active=batch([(reference,candidate)],roi)[0]
    except ValueError:return {"status":"invalid"}
    return dict(status="pass" if min(full,active)>.95 else "review",full=full,active=active,
                diff_bbox=changed(reference,candidate))
