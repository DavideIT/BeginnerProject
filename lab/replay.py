"""Replay a normalized action tape on a disposable Android emulator. Nothing is uploaded."""
from pathlib import Path
import json,time,hashlib,subprocess,re,sys,os
from io import BytesIO
from PIL import Image
import numpy as np
from gate import ssim
def emit(code):
    if re.fullmatch('[A-Z0-9_]+',code): print('DIAG_'+code,flush=True)
def require(cond,code):
    if not cond: raise RuntimeError(code)
def adb(*args,raw=False):
    p=subprocess.run(['adb','-s','emulator-5554',*map(str,args)],capture_output=True,timeout=140)
    if p.returncode:
        stage='_'.join(str(k).upper() for k in args[:3] if k in ('shell','pm','clear','am','start','dumpsys','logcat','input','cmd','exec-out','screencap')).replace('-','_')
        raise RuntimeError('ADB_'+stage)
    return p.stdout if raw else p.stdout.decode(errors='replace').strip()
def sh(*args):return adb('shell',*args)
def focus(pkg):
    return any(pkg+'/' in l and ('resumedactivity' in l.lower() or 'mresumed=' in l.lower()) for l in sh('dumpsys','activity','activities').splitlines())
def health(pkg):
    if not focus(pkg):
        crash=sh('logcat','-b','crash','-d','-t','150')
        if pkg in crash:
            errors=['RuntimeException','ClassNotFoundException','NoClassDefFoundError','IllegalArgumentException','ClassCastException','ActivityNotFoundException','NoSuchMethodError','Resources$NotFoundException','VerifyError','ExceptionInInitializerError','SQLiteException','IndexOutOfBoundsException','UnsatisfiedLinkError','SecurityException','TimeoutException','UnsupportedOperationException','IOException','NumberFormatException','RemoteServiceException','IllegalStateException','NullPointerException']
            for error in errors:
                if error in crash:emit('TYPE_'+error.replace('$','_').upper())
            for k,v in [('UnsatisfiedLinkError','LINK'),('signal ','NATIVE'),('NullPointerException','NULL'),('SecurityException','SECURITY'),('OutOfMemoryError','OOM'),('IllegalStateException','STATE')]:
                if k in crash: raise RuntimeError('CRASH_'+v)
            raise RuntimeError('CRASH')
        focus_dump=sh('dumpsys','activity','activities')
        lines=' '.join(l for l in focus_dump.splitlines() if 'resumedactivity' in l.lower() or 'mresumed=' in l.lower())
        if (os.environ.get('SLOT')=='3' and
            re.search(r'com\.(?:google\.)?android\.permissioncontroller/[^ ]*GrantPermissionsActivity',lines)):
            # No permission grants. Act only on the unique Android system denial button.
            import xml.etree.ElementTree as ET
            def denial():
                sh('uiautomator','dump','/data/local/tmp/lab.xml')
                root=ET.fromstring(sh('cat','/data/local/tmp/lab.xml'))
                matches=[]
                for node in root.iter('node'):
                    app=node.get('package','')
                    if app not in ('com.android.permissioncontroller','com.google.android.permissioncontroller'):continue
                    if node.get('resource-id')!=app+':id/permission_deny_button':continue
                    if node.get('enabled')!='true' or node.get('clickable')!='true':continue
                    coords=[int(v) for v in re.findall('[0-9]+',node.get('bounds',''))]
                    if len(coords)==4:
                        x0,y0,x1,y1=coords
                        if 0<=x0<x1<=720 and 0<=y0<y1<=1280:matches.append(((x0+x1)//2,(y0+y1)//2))
                require(len(matches)==1,'DENY_UNAVAILABLE')
                return matches[0]
            xy=denial()
            require(denial()==xy,'DENY_MOVED')
            active=sh('dumpsys','activity','activities')
            require(any('resumedactivity' in l.lower() and 'permissioncontroller/' in l and 'GrantPermissionsActivity' in l for l in active.splitlines()),'DIALOG_MOVED')
            sh('input','tap',*xy)
            emit('SYSTEM_PERMISSION_DENIED')
            time.sleep(1.5)
            if focus(pkg):return
        for part,code in [('permissioncontroller','PERMISSION'),('launcher','HOME'),('vending','STORE'),('com.google.android.gms','SERVICES'),('resolver','RESOLVER'),('chrome','EXTERNAL')]:
            if part in lines.lower():raise RuntimeError('FOCUS_'+code)
        raise RuntimeError('FOCUS_UNKNOWN')
def launch(pkg):
    activity=sh('cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER',pkg).splitlines()[-1]
    require(re.fullmatch(re.escape(pkg)+r'/[\w.$]+',activity),'LAUNCHER')
    output=sh('am','start','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-f','0x10200000','-n',activity)
    require('Error' not in output,'LAUNCH_ERROR')
    for _ in range(25):
        if focus(pkg):return
        time.sleep(.6)
    health(pkg)
def frame():
    data=adb('exec-out','screencap','-p',raw=True)
    im=Image.open(BytesIO(data))
    require(im.size in ((720,1280),(1280,720)) and im.format=='PNG','SIZE')
    return data,np.asarray(im.convert('RGB'))
def action(pkg,a):
    op=a['op']
    health(pkg)
    if op=='resume':
        sh('input','keyevent','KEYCODE_HOME')
        time.sleep(3)
        require(not focus(pkg),'PAUSE')
        launch(pkg)
    elif op=='restart':
        sh('am','force-stop',pkg)
        launch(pkg)
    elif op in ('tap','swipe'):
        coords=a['xy']
        require(len(coords)==(2 if op=='tap' else 4) and all(0<=c<1 for c in coords),'INPUT')
        _,im=frame()
        h,w=im.shape[:2]
        pixels=[int(c*(w if i%2==0 else h)) for i,c in enumerate(coords)]
        if op=='swipe':
            require(1<=a['duration_ms']<=5000,'DURATION')
            pixels.append(int(a['duration_ms']))
        sh('input',op,*pixels)
    else:require(op=='observe','ACTION')
def settle(pkg,seconds):
    start=time.monotonic()
    prior=None
    stable=0
    while time.monotonic()-start<seconds:
        health(pkg)
        data,im=frame()
        thumb=im[::6,::6].astype(float)
        if prior is not None and prior.shape==thumb.shape and thumb.std()>5 and abs(thumb-prior).mean()<1.2:
            stable+=1
            if stable>=2:
                return data,im,int((time.monotonic()-start)*1000)
        else:stable=0
        prior=thumb
        time.sleep(.65)
    raise RuntimeError('UNSTABLE')
def replay(pkg,tape,folder):
    folder.mkdir()
    require('Success' in sh('pm','clear',pkg),'CLEAR')
    emit('CLEARED')
    sh('logcat','-b','crash','-c')
    launch(pkg)
    emit('RESUMED')
    log=[]
    for i,a in enumerate(tape):
        action(pkg,a)
        wait=a.get('min_wait',1)
        if i==0:
            t0=time.monotonic()
            for moment in (8,20):
                if wait<moment:break
                time.sleep(max(0,t0+moment-time.monotonic()))
                health(pkg)
                emit('ACTIVE_'+str(moment))
            time.sleep(max(0,t0+wait-time.monotonic()))
        else:time.sleep(wait)
        data,im,ms=settle(pkg,a.get('timeout',22))
        health(pkg)
        (folder/f'{i:03}.png').write_bytes(data)
        log.append(dict(step=i,action=a,settle_ms=ms,sha256=hashlib.sha256(data).hexdigest()))
        (folder/'events.json').write_text(json.dumps(log))
        emit('STEP_%d'%i)
    sh('am','force-stop',pkg)
    return log
def trial():
    require(sh('getprop','ro.kernel.qemu')=='1' and os.environ.get('GITHUB_ACTIONS')=='true','ENV')
    pkg,other=sys.argv[1:3]
    for name in (pkg,other):require(re.fullmatch(r'[a-zA-Z0-9_.]+',name),'NAME')
    tape=[dict(op='observe',min_wait=36,timeout=45),dict(op='resume',min_wait=8)]
    if os.environ.get('SLOT')=='8':
        # Recheck at fixed longer waits. Do not rank frames or replace the earlier observations.
        tape=[dict(op='observe',min_wait=65,timeout=45),dict(op='resume',min_wait=30)]
    base=Path('sessions')
    base.mkdir()
    for tag,name in [('A',pkg),('B',pkg),('C',other)]:
        emit(tag+'_START')
        try: replay(name,tape,base/tag)
        except RuntimeError as err:emit(tag+'_'+str(err))
        except Exception:emit(tag+'_ERROR')
    for i in range(len(tape)):
        paths=[base/x/f'{i:03}.png' for x in 'ABC']
        if not all(p.is_file() for p in paths[:2]):continue
        a,b=[np.asarray(Image.open(p).convert('RGB')) for p in paths[:2]]
        if a.shape!=b.shape:
            emit('REF_ROTATION')
            continue
        score=ssim(a,b)
        emit('REPEAT_%d_%05d'%(i,max(0,int(10000*score))))
        h,w=a.shape[:2]
        boxes=[(slice(y*h//3,(y+1)*h//3),slice(x*w//3,(x+1)*w//3)) for y in range(3) for x in range(3)]
        floor=min(ssim(a[box],b[box]) for box in boxes)
        emit('GRID_%d_%05d'%(i,max(0,int(10000*floor))))
        if min(score,floor)>=.95 and paths[2].is_file():
            c=np.asarray(Image.open(paths[2]).convert('RGB'))
            if c.shape!=a.shape:
                emit('ORIENTATION')
                continue
            emit('DIFFERENCE_%d_%d'%(i,int(abs(a.astype(float)-c).mean()*100)))
    if (Path(__file__).parent/'pilot.py').is_file():
        import pilot
        try:pilot.play(other,base/'touch')
        except RuntimeError as err:
            emit('TOUCH_'+str(err))
            raise
        except Exception as err:
            emit('TOUCH_ERROR')
            raise
    require(all((base/t/'001.png').exists() for t in 'ABC'),'PARTIAL')
if __name__=='__main__':trial()
