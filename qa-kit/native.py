"""One isolated device per game. Only authenticated gestures, encrypted captures and numeric diagnostics."""
import subprocess,os,json,base64,time,hashlib,zipfile,io,sys,re,array,wave,math
from pathlib import Path
from nacl.secret import SecretBox
from PIL import Image,ImageStat,ImageChops
from vision import batch,quality,evaluate,audio
cfg=json.loads(Path(".config").read_text())
task=os.environ["QA_TASK"]
runid=os.environ["GITHUB_RUN_ID"]+"-"+os.environ["GITHUB_RUN_ATTEMPT"]
repo="repos/"+os.environ["GITHUB_REPOSITORY"]+"/contents/qa-exchange/"+runid+"/"
branch=os.environ["GITHUB_REF_NAME"]
cipher=SecretBox(bytes.fromhex(cfg["output"]))
commands=SecretBox(bytes.fromhex(cfg["control"]))
app=cfg["app"]
pkg=app["package"]
start=time.monotonic()
stats={}
def metric(name,value):
    print("METRIC",name,json.dumps(value,separators=(",",":")),flush=True)
def gh(args,raw=None):
    return subprocess.run(["gh","api"]+args,input=raw,capture_output=True,timeout=60)
def put(label,data):
    name=task+"-"+label+".bin"
    payload=dict(branch=branch,message="Encrypted QA capture "+task+" "+label,
                 content=base64.b64encode(bytes(cipher.encrypt(data))).decode())
    for i in range(3):
        q=gh(["-X","PUT",repo+name,"--input","-"],json.dumps(payload).encode())
        if not q.returncode:return
        time.sleep(2**i)
    raise RuntimeError("encrypted transfer")
def receive(label):
    until=time.monotonic()+cfg.get("timeout",150)
    while time.monotonic()<until:
        q=gh([repo+task+"-"+label+".txt?ref="+branch,"-H","Accept: application/vnd.github.raw+json"])
        if not q.returncode:
            cmd=json.loads(commands.decrypt(base64.b64decode(q.stdout)))
            assert (cmd["rid"],cmd["label"],cmd["task"])==(runid,label,task)
            return cmd
        time.sleep(3)
    return {}
safe={k:v for k,v in os.environ.items() if k not in ("GH_TOKEN","GITHUB_TOKEN")}
def run(*a,timeout=40,ok=True):
    p=subprocess.run(list(map(str,a)),capture_output=True,timeout=timeout,env=safe)
    if ok and p.returncode:raise RuntimeError("command failed "+a[0])
    return p.stdout
def adb(*a,**kw):return run("adb",*a,**kw)
def sh(*a,**kw):return adb("shell",*a,**kw).decode(errors="replace").strip()
def focus():
    return next((s for s in sh("dumpsys","window").splitlines() if "mCurrentFocus" in s),"")
def foreground():
    return pkg+"/" in focus() and bool(sh("pidof",pkg,ok=False))
def screen(name):
    data=adb("exec-out","screencap","-p")
    frame=Image.open(io.BytesIO(data)).convert("RGB")
    assert frame.size==tuple(cfg["size"])
    frame.save(name+".png")
    return frame
def await_scene(name,limit=35,reference=None):
    # Do not advance on a splash, a black surface or a system overlay.
    deadline=time.monotonic()+limit
    prev=None
    while time.monotonic()<deadline:
        if foreground():
            im=screen(name)
            small=im.resize((90,160))
            if reference is not None:
                sim=ImageStat.Stat(ImageChops.difference(small,reference)).mean
                if max(sim)<16:return im
            elif prev and ImageStat.Stat(small.convert("L")).stddev[0]>4:
                delta=ImageStat.Stat(ImageChops.difference(small,prev)).mean
                if max(delta)<7:return im
            prev=small
        time.sleep(.45)
    raise TimeoutError("expected scene not reached")
def check_and_install():
    src=Path("bundle.xapk")
    parts=sorted(Path("parts",task).glob("*.part"))
    if len(parts)!=app["count"]:raise ValueError("chunk count")
    with src.open("wb") as f:
        for p in parts:f.write(p.read_bytes())
    with src.open("rb") as f:
        if hashlib.file_digest(f,"sha256").hexdigest()!=app["sha256"]:raise ValueError("digest")
    paths=[]
    with zipfile.ZipFile(src) as z:
        m=json.loads(z.read("manifest.json"))
        assert (m["package_name"],m["version_name"])==(pkg,app["version"])
        for i,k in enumerate(app["apk"]):
            p=Path(f"split{i}.apk");p.write_bytes(z.read(k));paths.append(p)
    assert cfg["abi"] in sh("getprop","ro.product.cpu.abilist").split(",")
    assert b"Success" in adb("install-multiple","--abi",cfg["abi"],*paths,timeout=140)
    assert "package:" in sh("pm","path",pkg)
    return sh("cmd","package","resolve-activity","--brief","-a","android.intent.action.MAIN","-c","android.intent.category.LAUNCHER","-p",pkg).splitlines()[-1]
def launch(component):
    assert component.startswith(pkg+"/")
    sh("am","start","-n",component,"-a","android.intent.action.MAIN","-c","android.intent.category.LAUNCHER","-f","0x10200000")

film=None
events=[]
def mark(kind,**fields):
    if film is not None:events.append(dict(t=round(time.monotonic()-film[0],4),kind=kind,**fields))

def start_film():
    global film
    def spawn(args):
        return subprocess.Popen(args,env=safe,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    port=adb("forward","tcp:0","localabstract:scrcpy").decode().strip()
    srv=spawn(["adb","shell","CLASSPATH=/data/local/tmp/scrcpy-server.jar","app_process","/","com.genymobile.scrcpy.Server","5.1","tunnel_forward=true","video=false","audio=true","audio_codec=raw","control=false","cleanup=false","raw_stream=true"])
    time.sleep(2)
    a=spawn(["ffmpeg","-v","error","-nostdin","-y","-f","s16le","-ar","48000","-ac","2","-i","tcp://127.0.0.1:"+port,"-ar","16000","-ac","1","game.wav"])
    t=time.monotonic()
    v=spawn(["adb","shell","screenrecord","--bit-rate","2200000","--time-limit","179","/sdcard/game.mp4"])
    film=(t,v,srv,a,port)
    time.sleep(1.2)
    mark("prompt")

def finish_film():
    if film is None:return
    t,v,srv,a,port=film
    time.sleep(1)
    mark("end")
    sh("pkill","-INT","screenrecord",ok=False)
    try:v.wait(9)
    except subprocess.TimeoutExpired:v.terminate()
    srv.terminate()
    if a.poll() is None:a.terminate()
    try:a.wait(6)
    except subprocess.TimeoutExpired:a.kill()
    adb("forward","--remove","tcp:"+port,ok=False)
    adb("pull","/sdcard/game.mp4","raw.mp4")
    duration=float(run("ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0","raw.mp4").strip())
    try:pcm=audio("game.wav")
    except Exception:pcm=None
    sound=bool(pcm and pcm["peak"]>0)
    args=["ffmpeg","-loglevel","error","-y","-i","raw.mp4"]
    if sound:args+=["-i","game.wav","-c:a","aac","-b:a","56k"]
    args+=["-vf","fps=15","-c:v","libx264","-preset","veryfast","-crf","18","-pix_fmt","yuv420p","-g","30","game.mp4"]
    run(*args,timeout=150)
    blob=Path("game.mp4").read_bytes()
    chunks=0
    for i in range(0,len(blob),3000000):
        put("movie%02d"%chunks,blob[i:i+3000000])
        chunks+=1
    data=dict(timeline=events,seconds=duration,parts=chunks,audio=pcm,sha256=hashlib.sha256(blob).hexdigest())
    put("times",json.dumps(data).encode())
    metric("film",dict(seconds=duration,segments=chunks,events=len(events),bytes=len(blob),sound=sound))

def input_moves(moves,spacing=.32):
    assert isinstance(moves,list) and len(moves)<=24
    for m in moves:
        assert len(m) in (2,4) and all(type(x)==int and 0<x<cfg["size"][j%2] for j,x in enumerate(m))
        if not foreground():raise ValueError("focus")
        mark("move",at=m)
        if len(m)==2:sh("input","tap",*m)
        else:sh("input","swipe",*m,450)
        time.sleep(min(max(float(spacing),.25),3))
def reference(rule):
    if 'blob' not in rule:return Path(rule['reference'])
    sha=rule['blob']
    assert re.fullmatch('[a-f0-9]{40}',sha)
    encrypted=SecretBox(bytes.fromhex(cfg['previous']))
    q=gh(['repos/'+os.environ['GITHUB_REPOSITORY']+'/git/blobs/'+sha,'-H','Accept: application/vnd.github.raw+json'])
    if q.returncode:raise IOError('reference fetch')
    p=Path('ref-%02d.jpg'%rule['index'])
    p.write_bytes(encrypted.decrypt(q.stdout))
    return p

def button_check(im,spec):
    import re
    # Gate private, explicitly listed one-time transitions. Never log text from the device.
    def crop(area):
        x,y,w,h=area
        return im.crop(tuple(round(d*1.6) for d in (x,y,x+w,y+h)))
    def label(piece,white=False):
        if white:
            a=piece.convert('RGB')
            r,g,b=a.split()
            piece=ImageChops.darker(ImageChops.darker(r,g),b).point(lambda t:0 if t>185 else 255)
        else:
            piece=piece.convert('L')
        piece=piece.resize((piece.width*2,piece.height*2))
        piece.save('ocr.png')
        out=run('tesseract','ocr.png','stdout','--psm','7',timeout=5,ok=False).decode(errors='ignore')
        return re.sub('[^a-z0-9]','',out.lower())
    area=spec['region']
    button=crop(area)
    if spec.get('overlay'):
        # The known, non-purchasable reward notice uses light text on a dim layer.
        if ImageStat.Stat(button.convert('L')).mean[0]>105:return False
        banner=crop(spec['banner'])
        accent=sum(r>180 and r>g*1.12 and g>b*1.4 for r,g,b in banner.getdata())
        if accent<banner.width*banner.height*.08:return False
        item=crop(spec['amount_area'])
        if sum(min(r,g,b)>185 for r,g,b in item.getdata())<item.width*item.height*.08:return False
        return label(crop(spec['text_area']))==spec['caption']
    if sum(g>100 and g>r*1.45 and g>b*1.45 for r,g,b in button.getdata())<button.width*button.height*.49:return False
    if not any(label(crop(spec['text_area']),w)==spec['caption'] for w in (True,False)):return False
    if spec.get('heading') and label(crop(spec['heading_area']))!=spec['heading']:return False
    return True

def terminal_notice(im,spec):
    # Terminal tutorial screens never authorize gestures. Check the level and exact notice twice.
    for area,caption in spec['labels']:
        x,y,w,h=area
        piece=im.crop(tuple(round(d*1.6) for d in (x,y,x+w,y+h))).convert('L')
        from PIL import ImageOps
        piece=ImageOps.autocontrast(piece)
        piece.resize((piece.width*2,piece.height*2)).save('terminal.png')
        out=run('tesseract','terminal.png','stdout','--psm','7',timeout=5,ok=False).decode(errors='ignore')
        if re.sub('[^a-z0-9]','',out.lower())!=caption:return False
    return True

def checkpoint(rule,ref,im):
    deadline=time.monotonic()+12
    optional=list(rule.get('intermediate',[]))
    region=rule.get('region',[45,146,360,485])
    compare=Path('pair.png')
    target=Path('target.png')
    Image.open(ref).convert('RGB').resize((450,800)).save(target)
    while True:
        im.resize((450,800)).save(compare)
        if ImageStat.Stat(im.convert('L')).stddev[0]<3:
            if time.monotonic()>deadline:raise ValueError('blank')
            im=screen("settling")
            continue
        q=batch([(target,compare)],region)[0]
        if min(q)>.95:return im,q
        if time.monotonic()>deadline:return im,q
        for opt in optional:
            if opt.get("caption"):
                if not button_check(im,opt):continue
                if not foreground() or not button_check(screen("confirm"),opt):continue
                x,y,w,h=opt['region']
                move=[round(1.6*(x+w/2)),round(1.6*(y+h/2))]
                metric("advance_"+str(rule["index"])+"_"+str(len(optional)),dict(confirmed=True,inputs=1))
                input_moves([move])
                optional.remove(opt)
                if opt.get('observe'):
                    # Check the first fully rendered frame before a timed overlay.
                    for _ in range(8):
                        if not foreground():raise ValueError('lost foreground')
                        im=screen('arrival')
                        im.resize((450,800)).save(compare)
                        if ImageStat.Stat(im.convert('L')).stddev[0]<3:continue
                        v=batch([(target,compare)],region)[0]
                        if min(v)>.95:return im,v
                else:time.sleep(2.5)
                deadline=time.monotonic()+16
                break
            guard=Path('guard.png')
            Image.open(opt['reference']).convert('RGB').resize((450,800)).save(guard)
            v=batch([(guard,compare)],opt['region'])[0]
            fixed=[batch([(guard,compare)],area)[0][1] for area in opt.get('also',[])]
            # Only use a multi-region guard on an optional transition with variable animated art.
            # The gameplay checkpoint always requires both full-frame SSIM and the board SSIM.
            if (min(v)>.95 if len(fixed)<2 else min([v[1],*fixed])>.95):
                metric('guard_'+str(rule['index']),dict(ssim=v,landmarks=fixed,inputs=len(opt['moves'])))
                input_moves(opt['moves'],opt.get('spacing',.6))
                optional.remove(opt)
                time.sleep(min(max(float(opt['settle']),.5),6))
                deadline=time.monotonic()+16
                break
        time.sleep(.5)
        if not foreground():raise ValueError('lost foreground')
        im=screen('current')

def extra(rule,tutorial=False):
    if 'follow' not in cfg:return
    plan=cfg['follow']
    mark("extra",level=rule['level'])
    if tutorial:
        # Only accept a separately authenticated free tutorial control.
        for j in range(2):
            if not foreground():raise ValueError("background")
            screen("guard")
            x,y,w,h=plan['free_roi']
            ref=Image.open(plan['example']).convert('RGB').crop((x,y,x+w,y+h))
            current=Image.open('guard.png').convert('RGB')
            def error(item):return sum(ImageStat.Stat(ImageChops.difference(ref,item)).mean)
            crop=min((current.crop((x+i,y+j,x+i+w,y+j+h)) for i in range(-9,10) for j in range(-14,15)),key=error)
            ref.save('ref_control.png');crop.save('shown_control.png')
            sim=batch([('ref_control.png','shown_control.png')],[0,0,w,h])[0]
            if min(sim)<.95:
                # A second positive check for an animated label, with the tutorial still in view.
                from PIL import ImageOps
                badge=crop.crop((9,12,w-8,h-12)).convert('L')
                ImageOps.autocontrast(badge).resize((260,144)).save('badge.png')
                label=run('tesseract','badge.png','stdout','--psm','7',timeout=5,ok=False).decode().lower().strip()
                if label=='free' and terminal_notice(current,rule['terminal_tutorial']):continue
            if min(sim)<.95:raise ValueError('free control changed')
        input_moves([plan['select']],.85)
        screen('selected')
        put('selected',Path('selected.png').read_bytes())
        if not foreground():raise ValueError('background')
        if ImageStat.Stat(Image.open('selected.png').convert('L').crop((80,170,630,940))).mean[0]<180:
            input_moves([plan['target']],1.1)
    screen('entry')
    put('entry',Path('entry.png').read_bytes())
    mark('play',level=rule['level'])
    for move in plan['moves']:
        if any(not (40<=x<=680 and 150<=y<=950) for x,y in zip(move[::2],move[1::2])):raise ValueError('outside board')
        im=screen('playing')
        if not foreground() or ImageStat.Stat(im.convert('L').crop((80,170,630,940))).mean[0]<170:break
        input_moves([move],plan['interval'])
    time.sleep(1.3)
    screen('result')
    put('result',Path('result.png').read_bytes())
    mark('result',level=rule['level'])

def interact():
    total_wait=0; actions=[];selected=False; victory=False
    replay={s['index']:s for s in cfg.get('replay',[])}
    auto=0; verified=[];controls=[]; touched=False
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        refs={i:pool.submit(reference,s) for i,s in replay.items()}
        for i in range(22):
            im=await_scene("current",22)
            label=f"step{i:02}"
            step=None
            if i in replay:
                mark("waiting",step=i)
                rule=replay[i]
                im,values=checkpoint(rule,refs[i].result(),im)
                alt=rule.get('terminal_tutorial')
                if alt and not rule['moves'] and i==max(replay) and min(values)<=.95:
                    metric('unobstructed',dict(index=i,ssim=values))
                    if terminal_notice(im,alt) and foreground() and terminal_notice(screen('terminal_view'),alt):
                        metric('terminal_level',dict(level=rule['level'],ocr=True))
                        if 'reference' in alt and Path(alt['reference']).is_file():
                            im.resize((450,800)).save('observed.png')
                            Image.open(alt['reference']).convert('RGB').save('tutorial.png')
                            values=batch([('tutorial.png','observed.png')],rule['region'])[0]
                            metric('terminal_tutorial',dict(ssim=values))
                        else:
                            put('terminal',Path('terminal_view.png').read_bytes())
                            if cfg.get("record_game"):
                                mark('tutorial',level=rule['level'])
                                extra(rule,True)
                                metric('endpoint',dict(ocr=True,level=rule['level'],reference=False))
                                return selected,victory
                            raise AssertionError('missing tutorial reference')
                mark("checkpoint",step=i,level=rule.get('level',0))
                metric('match',dict(index=i,ssim=values))
                if min(values)>.95:
                    step=rule;auto+=1
                    if rule.get('level'):verified.append(rule['level'])
            if step is None:
                stream=io.BytesIO()
                im.resize((450,800)).save(stream,format="JPEG",quality=91)
                put(label,stream.getvalue())
                if cfg.get('strict_replay'):raise AssertionError('unexpected scene')
                t=time.monotonic();step=receive(label)
                total_wait+=time.monotonic()-t
            if not step:break
            if step.get("save"):
                section=step["save"]
                assert section in ("board","win","next","intro","menu")
                im.save(section+".png")
                put(section,Path(section+".png").read_bytes())
                if section=="board":
                    selected=True
                    sample=Path("proto",task+".png")
                    if sample.is_file():
                        scores=batch([("board.png",sample)],cfg['roi'])[0]
                        metric("board_raw",dict(ssim=scores,alignment="review",method="first-prototype-board"))
                    time.sleep(.6)
                    screen("second")
                    if quality("second.png")["sd"]>=3:
                        metric("board_repeat",dict(ssim=batch([("board.png","second.png")],cfg["roi"])[0]))
                if section in ("win","next") and selected and touched:victory=True
            moves=step.get("moves",[])
            if not moves:
                extra(rule)
                break
            actions.append(moves)
            if selected:touched=True
            time.sleep(min(max(float(step.get('ready',0)),0),8))
            input_moves(moves,step.get('spacing',.32))
            time.sleep(min(max(float(step.get("settle",1)),.25),8))
    put("trace",json.dumps(actions).encode())
    metric("interaction",dict(board=selected,observed_transition=victory,inputs=sum(map(len,actions)),decision_wait_s=round(total_wait,2),
                                levels=verified,automatic=auto,wall_s=round(time.monotonic()-start,2)))
    if replay and cfg.get("strict_replay"):
        assert auto==len(replay) and verified==cfg["expected_levels"]
    return selected,victory

def record():
    port=adb("forward","tcp:0","localabstract:scrcpy").decode().strip()
    def spawn(args):
        return subprocess.Popen(args,env=safe,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    srv=spawn(["adb","shell","CLASSPATH=/data/local/tmp/scrcpy-server.jar","app_process","/","com.genymobile.scrcpy.Server","5.1","tunnel_forward=true","video=false","audio=true","audio_codec=raw","control=false","cleanup=false","raw_stream=true"])
    time.sleep(2)
    a=spawn(["ffmpeg","-v","error","-nostdin","-y","-f","s16le","-ar","48000","-ac","2","-i","tcp://127.0.0.1:"+port,"-t","10","-ar","16000","-ac","1","sound.wav"])
    v=spawn(["adb","shell","screenrecord","--bit-rate","1800000","--time-limit","10","/sdcard/qa.mp4"])
    for proc in (a,v):
        try:proc.wait(16)
        except subprocess.TimeoutExpired:proc.kill()
    srv.terminate()
    adb("forward","--remove","tcp:"+port,ok=False)
    adb("pull","/sdcard/qa.mp4","launch.mp4")
    run("ffmpeg","-v","error","-xerror","-i","launch.mp4","-map","0:v:0","-f","null","-")
    duration=float(run("ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0","launch.mp4").strip())
    try:
        pcm=audio("sound.wav")
        run("ffmpeg","-nostdin","-loglevel","error","-y","-i","launch.mp4","-i","sound.wav","-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","64k","clip.mp4")
    except Exception:pcm=None
    clip=Path("clip.mp4") if Path("clip.mp4").exists() else Path("launch.mp4")
    if 0<clip.stat().st_size<3300000:put("sample",clip.read_bytes())
    metric("media",dict(seconds=duration,audio=pcm))
    if duration<8:raise ValueError("short video")

def main():
    component=check_and_install()
    t=time.monotonic()
    metric("installed",dict(seconds=round(t-start,2),splits=len(app["apk"])))
    launch(component)
    ref=Image.open(cfg["welcome"]).convert("RGB").resize((90,160))
    im=await_scene("initial",80,ref)
    elapsed=round(time.monotonic()-t,2)
    metric("foreground",{"seconds":elapsed})
    record()
    await_scene("before",15,ref)
    sh("input","keyevent","HOME")
    for _ in range(20):
        if not foreground():break
        time.sleep(.2)
    assert not foreground()
    launch(component)
    await_scene("after",30,ref)
    values=batch([("before.png","after.png"),(cfg["welcome"],"after.png")],cfg["roi"])
    metric("lifecycle",dict(total_s=round(time.monotonic()-start,2),resume=values[0],prior=values[1],app_active=foreground()))
    for name in ("before","after"):put(name,Path(name+".png").read_bytes())
    if not cfg.get("allow_welcome"):return
    screen("prompt")
    check=evaluate(cfg["welcome"],"prompt.png",cfg["button_roi"],aligned=True)
    if check.get("active",0)<.97 or check.get("full",0)<.93:
        put("prompt",Path("prompt.png").read_bytes())
        raise ValueError("unexpected welcome")
    if cfg.get("record_game"):start_film()
    input_moves([cfg["button"]])
    metric("welcome",dict(matched=check["active"],tapped=True))
    for _ in range(18):
        time.sleep(.5)
        if not foreground():continue
        frame=screen("progress")
        if max(ImageStat.Stat(ImageChops.difference(frame.resize((90,160)),ref)).mean)>16:break
    else:raise ValueError("welcome unchanged")
    chosen,transition=interact()
    if not chosen or not transition:raise AssertionError("manual level verification incomplete")

if __name__=="__main__":
    try:
        try:main()
        finally:finish_film()
    except Exception as e:
        import traceback
        metric("blocked",dict(reason=type(e).__name__,line=traceback.extract_tb(e.__traceback__)[-1].lineno))
        try:
            screen("issue")
            put("issue",Path("issue.png").read_bytes())
            put("detail",traceback.format_exc().encode())
        except Exception:pass
        sys.exit(1)
