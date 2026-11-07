"""Delete only stale regenerable caches; keep all source/reference/output evidence."""
from pathlib import Path
import json,time,shutil,urllib.request
RUN=Path('/root/minimax-node/outputs/runtime/dancer276-final-768p50-20261107')
before=shutil.disk_usage('/').free;removed=[];freed=0
# Temp caches can be needed by a live task, so only clear while Comfy is idle.
q=json.load(urllib.request.urlopen('http://127.0.0.1:8188/queue'))
idle=not q.get('queue_running') and not q.get('queue_pending')
for root in [Path('/root/.cache/pip'),Path('/root/.cache/uv')]+([Path('/root/minimax-comfy/temp')] if idle else []):
 if not root.is_dir():continue
 for p in root.rglob('*'):
  if not p.is_file() or p.is_symlink() or time.time()-p.stat().st_mtime<6*3600:continue
  assert p.resolve().is_relative_to(root.resolve());size=p.stat().st_size;p.unlink();freed+=size;removed.append(str(p))
if idle:
 req=urllib.request.Request('http://127.0.0.1:8188/free',data=json.dumps({'unload_models':False,'free_memory':True}).encode(),headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(req) as r:assert r.status==200;r.read()
report={'time':time.time(),'idle':idle,'removed':removed,'freed_bytes':freed,'free_before':before,'free_after':shutil.disk_usage('/').free,'kept':'all source videos, reference images, approved outputs, model weights and task histories'}
(RUN/('cleanup-'+str(int(time.time()))+'.json')).write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='removed'}))
