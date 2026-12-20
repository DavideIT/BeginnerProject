"""Score matching game scenes only. Missing evidence never produces a fidelity pass."""
from pathlib import Path
import math, json, statistics, subprocess, sys
import numpy as np
from vision import batch, perceptual, changed, quality

def signal(file,start,seconds):
    data=subprocess.check_output(["ffmpeg","-v","error","-nostdin","-ss",str(start),"-i",file,
        "-t",str(seconds),"-vn","-ac","1","-ar","16000","-f","s16le","-"])
    return np.frombuffer(data,dtype="<i2").astype(np.float64)/32768

def audio_offset(a,b,window=1600):
    # Positive lag means that the candidate is later.
    if min(len(a),len(b))<2*window:return None
    n=min(len(a),len(b))
    a=a[:n]-a[:n].mean();b=b[:n]-b[:n].mean()
    denom=np.linalg.norm(a)*np.linalg.norm(b)
    if denom<=n*1e-10:return None
    width=1<<(2*n-1).bit_length()
    corr=np.fft.irfft(np.fft.rfft(b,width)*np.fft.rfft(a,width).conj(),width)/denom
    curve=np.r_[corr[-window:],corr[:window+1]]
    i=int(curve.argmax())
    return dict(lag_ms=round((i-window)/16,4),correlation=round(float(curve[i]),6))

def grade(c):
    issues=[]
    def check(cond,code):
        if not cond:issues.append(code)
    report={"issues":issues,"status":"blocked"}
    if not c.get("aligned") or not c.get("pairs"):
        issues.append("unmatched");return report
    identity=("game","layout","phase","moves")
    for x in c["pairs"]:
        for k in identity:
            if k not in x["reference"] or k not in x["candidate"] or x["reference"][k]!=x["candidate"][k]:
                issues.append("mismatch:"+k);return report
    pairs=[(p["reference"]["png"],p["candidate"]["png"]) for p in c["pairs"]]
    try:
        scores=batch(pairs,c["roi"])
    except (ValueError,FileNotFoundError):
        issues.append("invalid frame or ROI");return report
    report.update(ssim=scores,changed=[changed(*p) for p in pairs])
    check(min(map(min,scores))>.95,"ssim")
    check(c.get("roi_verified") is True,"unverified_active_area")
    if c.get("lpips",True):
        try:
            values=perceptual(pairs)
            report["lpips"]=values
            check(max(values)<.05,"lpips")
        except Exception:issues.append("missing_lpips")
    else:issues.append("missing_lpips")
    events=c.get("timing_ms",[])
    points=c.get("paired_landmarks_px",[])
    if events:
        report["max_animation_error_ms"]=max(abs(a-b) for a,b in events)
        check(report["max_animation_error_ms"]<33,"animation")
    else:issues.append("missing_timing")
    if points:
        report["max_geometry_error_px"]=max(math.dist(a,b) for a,b in points)
        check(report["max_geometry_error_px"]<2,"geometry")
    else:issues.append("missing_geometry")
    clip=c.get("audio")
    if clip:
        a,b=[signal(clip[k]["file"],clip[k]["start"],clip["seconds"]) for k in ("reference","candidate")]
        offset=audio_offset(a,b)
        report["audio"]=offset
        check(offset is not None and abs(offset["lag_ms"])<30 and offset["correlation"]>=.95,"audio")
    else:issues.append("missing_audio")
    check(c.get("same_outcome") is True,"game_state")
    report["status"]="review" if issues else "thresholds_passed"
    return report

if __name__=="__main__":
    r=grade(json.loads(Path(sys.argv[1]).read_text()))
    print(json.dumps(r))
    sys.exit(0 if r["status"]=="thresholds_passed" else 1)
