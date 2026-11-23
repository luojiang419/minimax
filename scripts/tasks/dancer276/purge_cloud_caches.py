"""User-requested purge of uploaded assets and regenerable generation caches."""
from pathlib import Path
import json,time,hashlib,urllib.request,shutil
ROOT=Path('/root/minimax-node');COMFY=Path('/root/minimax-comfy');RUN=ROOT/'outputs/runtime/dancer276-final-768p50-20261107'
def api(path,data=None):
 req=urllib.request.Request('http://127.0.0.1:8188'+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=60) as r:
  content=r.read();return json.loads(content) if content else {}
q=api('/queue');assert not q['queue_running'] and not q['queue_pending'],'cannot purge active inputs'
state=json.loads((RUN/'state.json').read_text());assert state['status']=='canceled','production must be canceled first'
protected={str(p.resolve()):(p.stat().st_size,p.stat().st_mtime_ns) for p in (ROOT/'outputs/web').rglob('*') if p.is_file() and not p.is_symlink()}
targets={};skipped=[]
def add(p,reason,allowed):
 if p.is_symlink():skipped.append(str(p));return
 if p.is_file():
  assert p.resolve().is_relative_to(allowed.resolve())
  assert not p.resolve().is_relative_to((ROOT/'outputs/web').resolve())
  targets[str(p.resolve())]={'path':str(p.resolve()),'bytes':p.stat().st_size,'reason':reason}
for directory,reason in [(COMFY/'input','uploaded_generation_inputs'),(COMFY/'temp','generation_temporary_files'),(ROOT/'outputs/thumbnails','regenerable_thumbnails')]:
 if directory.exists():
  for p in directory.rglob('*'):
   if p.name not in {'.gitkeep','.gitignore','README.md'}:add(p,reason,directory)
clone=ROOT/'outputs/clone'
if clone.exists():
 for p in clone.rglob('*'):
  if p.name in {'source.mp4','image.png','clip.mp4','compose-0.mp4','concat.txt'} or (p.name.startswith('reference-') and p.suffix=='.mp4'):
   add(p,'uploaded_clone_source_or_derived_input_cache',clone)
  if p.name == 'asset.json' and ((p.parent/'source.mp4').exists() or (p.parent/'image.png').exists()):
   add(p,'uploaded_asset_index_removed_with_input',clone)
for p in (COMFY/'output').rglob('*'):
 if p.is_file() and '.h3' in p.parts and 'checkpoints' in p.parts:add(p,'generation_resume_checkpoint_cache',COMFY/'output')
for directory in [ROOT/'outputs/runtime/compiler-cache',Path('/root/.cache/pip'),Path('/root/.cache/uv')]:
 if directory.exists():
  for p in directory.rglob('*'):add(p,'regenerable_compiler_or_download_cache',directory)
if (RUN/'original.mov').exists():add(RUN/'original.mov','canceled_batch_uploaded_source_copy',RUN)
before=shutil.disk_usage('/').free;report={'authorized':'用户：帮我清理云服务器所有生成缓存和上传缓存','started_at':time.time(),'free_before':before,'targets':list(targets.values()),'skipped_symlinks':skipped,'protected_completed_outputs':len(protected),'kept':'models, application/runtime dependencies, completed works, completed native clips, prompt/workflow/history records; local originals untouched'}
(RUN/'cache-purge-plan.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
removed=0
for item in targets.values():
 p=Path(item['path']);p.unlink();removed+=item['bytes']
for directory in [COMFY/'input',COMFY/'temp',ROOT/'outputs/thumbnails',ROOT/'outputs/runtime/compiler-cache']:
 if directory.exists():
  for p in sorted(directory.rglob('*'),key=lambda x:len(x.parts),reverse=True):
   if p.is_dir() and not p.is_symlink():
    try:p.rmdir()
    except OSError:pass
for name,stats in protected.items():
 p=Path(name);assert p.is_file() and (p.stat().st_size,p.stat().st_mtime_ns)==stats,'completed output changed'
api('/free',{'unload_models':True,'free_memory':True})
report.update(status='completed',removed_files=len(targets),removed_logical_bytes=removed,free_after=shutil.disk_usage('/').free,finished_at=time.time(),generation_queue_empty=True,completed_outputs_unchanged=True,remaining_uploaded_files=sum(p.is_file() for p in (COMFY/'input').rglob('*') if p.name not in {'.gitkeep','.gitignore','README.md'}),remaining_temp_files=sum(p.is_file() for p in (COMFY/'temp').rglob('*')))
(RUN/'cache-purge-result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in report.items() if k not in {'targets','skipped_symlinks'}},ensure_ascii=False))
