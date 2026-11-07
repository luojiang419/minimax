"""One generation per locked 768P/50-step group; restart resumes prompt IDs."""
from pathlib import Path
import os,sys,json,time,hashlib,shutil,subprocess,urllib.request,fcntl,traceback
ROOT=Path('/root/minimax-node');sys.path.insert(0,str(ROOT))
os.environ['MINIMAX_COMFY_DIR']='/root/minimax-comfy';os.environ['MINIMAX_COMFY_INPUT_DIR']='/root/minimax-comfy/input';os.environ['MINIMAX_COMFY_OUTPUT_DIR']='/root/minimax-comfy/output'
from app.config import OUTPUT_DIR
from app.gpu_scheduler import reserve_video,finish_video,video_gpu_slot,mark_video_models
RUN=ROOT/'outputs/runtime/dancer276-final-768p50-20261107';manifest=json.loads((RUN/'manifest.json').read_text());record=RUN/'state.json'
lock=(RUN/'production.lock').open('a')
try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:raise SystemExit('already active')
s=json.loads(record.read_text()) if record.exists() else {'status':'prepared','groups':{},'policy':manifest['policy'],'started_at':time.time()}
def save():
 p=record.with_suffix('.tmp');p.write_text(json.dumps(s,ensure_ascii=False,indent=2));p.replace(record)
def api(path,data=None):
 req=urllib.request.Request('http://127.0.0.1:8188'+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json'})
 return json.load(urllib.request.urlopen(req,timeout=180))
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()
def outputs(v):
 if isinstance(v,dict):
  if v.get('filename','').endswith('.mp4'):
   root=Path('/root/minimax-comfy/temp' if v.get('type')=='temp' else '/root/minimax-comfy/output');p=root/v.get('subfolder','')/v['filename']
   if p.resolve().is_relative_to(root.resolve()) and p.exists():yield p
  for x in v.values():yield from outputs(x)
 elif isinstance(v,list):
  for x in v:yield from outputs(x)
try:
 info=api('/object_info');missing=[]
 for spec in manifest['groups']:
  for n in spec['graph'].values():
   if n['class_type'] not in info:missing.append(n['class_type'])
   if n['class_type'] in ['LoadImage','LoadVideo']:
    name=n['inputs'].get('image',n['inputs'].get('file'));p=Path('/root/minimax-comfy/input')/name
    assert p.exists(),str(p)
 assert not missing,missing
 (RUN/'preflight.json').write_text(json.dumps({'status':'passed','groups':len(manifest['groups']),'all_classes_available':True,'all_input_files_exist':True,'time':time.time()},indent=2))
 for spec in manifest['groups']:
  label=spec['label'];g=spec['graph'];e=s['groups'].setdefault(label,{'status':'prepared','shots':spec['shots'],'graph_sha256':spec['graph_sha256']})
  if e['status']=='done':assert sha(Path(e['file']))==e['sha256'];continue
  assert e['status'] not in ['failed','error'],'Previous failure requires inspection; noautomaticrerun'
  assert [n['inputs']['steps'] for n in g.values() if 'Scheduler' in n['class_type'] and 'steps' in n['inputs']]==[50]
  s.update(status='running',active_group=label);save();key='dancer276-final50-'+label;reserve_video(OUTPUT_DIR,key)
  try:
   with video_gpu_slot(OUTPUT_DIR):
    if not e.get('prompt_id'):
     q=api('/queue');assert not q['queue_running'] and not q['queue_pending'],'unexpectedoccupiedqueue'
     r=api('/prompt',{'prompt':g,'client_id':key});assert r.get('prompt_id') and not r.get('node_errors'),r
     e.update(status='running',prompt_id=r['prompt_id'],started_at=time.time());save();print(label,'submitted',e['prompt_id'],flush=True)
    while True:
     h=api('/history/'+e['prompt_id']).get(e['prompt_id'])
     if h:
      (RUN/(label+'-history.json')).write_text(json.dumps(h,ensure_ascii=False,indent=2));assert h['status']['completed'] and h['status']['status_str']=='success',h['status']
      candidates=list(outputs(h['outputs']));assert candidates
      native=max(candidates,key=lambda p:p.stat().st_mtime);out=RUN/(label+'-raw.mp4');shutil.copy2(native,out)
      probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(out)]));v=next(x for x in probe['streams'] if x['codec_type']=='video');assert (v['width'],v['height'])==(1376,768),(label,v)
      subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(out),'-f','null','-'],check=True)
      e.update(status='done',file=str(out),sha256=sha(out),bytes=out.stat().st_size,probe=probe,finished_at=time.time(),elapsed_seconds=time.time()-e['started_at']);save();mark_video_models(OUTPUT_DIR);print(label,'DONE',e['elapsed_seconds'],flush=True)
      # Remove only this run's duplicate native output after verified copy.
      if native.name.startswith('dancer276-final76850-') and native.resolve()!=out.resolve():native.unlink();e['duplicate_native_cache_removed']=True;save()
      break
     time.sleep(8)
  except Exception as exc:e.update(status='failed',error=str(exc));save();raise
  finally:finish_video(OUTPUT_DIR,key)
 s.update(status='generation_complete_awaiting_assembly_and_visual_review',finished_at=time.time());save();print('ALL15GROUPS_DONE',flush=True)
except Exception as exc:s.update(status='error',error=str(exc),failed_at=time.time());save();traceback.print_exc();raise
