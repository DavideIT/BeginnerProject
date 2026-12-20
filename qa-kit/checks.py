from pathlib import Path
import numpy as np
from PIL import Image
from fidelity import audio_offset, grade
from planner import Cache,select
from driver import Session
import driver
import base64, json, tempfile
from nacl.secret import SecretBox
a=np.zeros(16000)
a[3600:3700]=np.random.default_rng(42).standard_normal(100)
assert audio_offset(a,np.roll(a,320))["lag_ms"]==20
assert audio_offset(a,np.roll(a,-720))["lag_ms"]==-45
assert audio_offset(a,a*0) is None
jobs=[{"id":"one","depends":["a/*"]},{"id":"two","depends":["b/*"]}]
assert select(jobs,["a/z"])==["one"]
assert select(jobs,["unknown"])==["one","two"]
assert grade({})["status"]=="blocked"
a={"game":"demo","phase":"ready","moves":[],"layout":1}
b=dict(a);b["layout"]=2
assert "mismatch:layout" in grade({"aligned":True,"pairs":[dict(reference=a,candidate=b)]})["issues"]
with tempfile.TemporaryDirectory() as d:
    p=Path(d)/"frame.png"
    Image.new("RGB",(64,64)).save(p)
    a.update(png=str(p))
    c={"aligned":True,"pairs":[dict(reference=a,candidate=a)],"roi":[0,0,32,32],"lpips":False}
    assert grade(c)["status"]=="blocked"
    Image.fromarray(np.random.default_rng(4).integers(0,255,(64,64,3),dtype=np.uint8)).save(p)
    r=grade(c)
    assert r["status"]=="review" and "missing_audio" in r["issues"]
    assert r["ssim"]==[(1.0,1.0)]
    recorded=[]
    def fake(url,body):
        recorded.append(body);return {"sha":"a"*40}
    driver.gh=fake
    s=Session({"public":"example/repo","branch":"qa/test","toolkit":"a"*40},Path(d))
    x=s.send(p.name)
    s.send(p.name)
    assert len(recorded)==1
    assert SecretBox(s.cipher.encode()).decrypt(base64.b64decode(recorded[0]["content"]),bytes.fromhex(x["nonce"]))==p.read_bytes()
    p.write_bytes(b"new")
    s.send(p.name)
    assert len(recorded)==2
print("PASS: audio, alignment, blank frame, missing evidence, selection, sealed delta roundtrip")
