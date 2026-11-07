"""Finish the locked one-pass generation with temporal conform, assembly and delivery."""
from pathlib import Path
import sys,time,json,subprocess,hashlib,uuid,urllib.request,fcntl,shutil
ROOT=Path('/root/minimax-node');sys.path.insert(0,str(ROOT));RUN=ROOT/'outputs/runtime/dancer276-final-768p50-20261107'
lock=(RUN/'finalize.lock').open('a')
try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:raise SystemExit('finalizer active')
record=RUN/'finalization.json';s=json.loads(record.read_text()) if record.exists() else {'status':'waiting_for_generation','work_id':uuid.uuid4().hex}
def save():
 p=record.with_suffix('.tmp');p.write_text(json.dumps(s,ensure_ascii=False,indent=2));p.replace(record)
save()
while True:
 state=json.loads((RUN/'state.json').read_text())
 if state['status']=='error':s.update(status='stopped_generation_failure',error=state.get('error'));save();raise SystemExit('generation failure; no rerun')
 if state['status'].startswith('generation_complete'):break
 time.sleep(15)
if not (RUN/'G910-cut.json').exists():
 import cv2,numpy as np
 cap=cv2.VideoCapture(state['groups']['G910']['file']);frames=[]
 while True:
  ok,f=cap.read()
  if not ok:break
  frames.append(cv2.cvtColor(cv2.resize(f,(96,54)),cv2.COLOR_BGR2GRAY).astype(np.float32))
 cap.release();f=np.stack(frames);wide=np.median(f[10:24],axis=0);close=np.median(f[65:85],axis=0)
 def dist(v,ref):return np.mean((v-ref)**2,axis=(1,2))
 a=dist(f,wide);b=dist(f,close);ratio=a/(a+b+1e-8);lo,hi=30,min(66,len(f)-2)
 # Camera transition is the crossing between the original full-body and face views.
 candidates=[i for i in range(lo,hi) if ratio[i]<=.5 and ratio[i+1]>.5]
 if candidates:
  i=max(candidates,key=lambda k:ratio[k+1]-ratio[k]);fraction=float((.5-ratio[i])/(ratio[i+1]-ratio[i]));cut=(i+fraction)/24
 else:
  i=int(np.argmax(np.diff(ratio[lo:hi])))+lo;cut=(i+.5)/24
 assert 1.25<=cut<=2.75,cut
 (RUN/'G910-cut.json').write_text(json.dumps({'native_cut_seconds':cut,'method':'native video structural-distance crossing between actual wide and face views; whole-sequence temporal conformance only','source_cut_seconds':62/30,'native_crossing_frame':cut*24,'ratio_profile':ratio.tolist(),'requires_visual_review':True},indent=2))
if not (RUN/'delivery.json').exists():
 s['status']='assembling';save();subprocess.run([sys.executable,str(RUN/'assemble.py')],check=True)
d=json.loads((RUN/'delivery.json').read_text());f=Path(d['file']);assert hashlib.sha256(f.read_bytes()).hexdigest()==d['sha256']
from app.config import WEB_OUTPUT_DIR
from app.library import WorkLibrary,WorkItem
target=WEB_OUTPUT_DIR/('clone-dancer276-final-768p50-'+s['work_id']+'.mp4')
if not target.exists():
 try:target.hardlink_to(f)
 except OSError:shutil.copy2(f,target)
assert hashlib.sha256(target.read_bytes()).hexdigest()==d['sha256']
lib=WorkLibrary();url='/outputs/'+target.name
if not any(w['id']==s['work_id'] for w in lib.list()):
 lib.add(WorkItem(id=s['work_id'],output=url,filename=target.name,prompt='任务276 768P50步单轮最终版：使用已验证提示词/参考/结构与时间锚重生成，无追加效果试跑；fb0986原批准768P50步镜头保留；原声与3秒担架。自动技术验收完成，待整片画面复查。',user_brief='舞者与观众全片 · 768P50步 · 待整片复查',resolution='1.0MP 16:9 - 1376x768',duration=1267/30,steps=50,seed=None,mode='references',first_frame=None,last_frame=None,reference_images=[],reference_videos=[],reference_audios=[],created_at=state['started_at'],completed_at=time.time(),elapsed_seconds=time.time()-state['started_at'],prompt_plan={'steps':50,'single_generation_per_group':True,'frames':1267,'sha256':d['sha256'],'native_groups':state['groups'],'no_post_person_mask_or_face_composite':True,'visual_review_pending':True,'manifest':str(RUN/'manifest.json')}))
with urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:7890'+url,headers={'Range':'bytes=0-1023'}),timeout=30) as response:assert response.status==206 and len(response.read())==1024
s.update(status='cloud_delivered_pending_visual_review',output=url,file=str(target),sha256=d['sha256'],bytes=d['bytes'],duration=1267/30,finished_at=time.time());save()
subprocess.run([sys.executable,str(RUN/'cleanup.py')],check=True)
print(json.dumps(s,ensure_ascii=False),flush=True)
