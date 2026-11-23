from pathlib import Path
import json,time,hashlib
from remote import connect,ROOT
OUT=ROOT/'outputs/dancer-clone276/final-768p50-20261107';RUN='/root/minimax-node/outputs/runtime/dancer276-final-768p50-20261107'
last=None
while True:
 try:
  c=connect();sf=c.open_sftp()
  with sf.open(RUN+'/state.json') as f:s=json.load(f)
  tmp=OUT/'state.tmp';tmp.write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(OUT/'state.json')
  for label,e in s['groups'].items():
   if e['status']!='done':continue
   dest=OUT/(label+'-raw.mp4')
   if not dest.exists():
    part=dest.with_suffix('.downloading');sf.get(e['file'],str(part));assert hashlib.sha256(part.read_bytes()).hexdigest()==e['sha256'];part.replace(dest);sf.get(RUN+'/'+label+'-history.json',str(OUT/(label+'-history.json')));print('downloaded',label,flush=True)
  status=(s['status'],s.get('active_group'),sum(x['status']=='done' for x in s['groups'].values()))
  if status!=last:print(json.dumps({'status':status[0],'active':status[1],'completed':status[2],'total':15,'active_prompt':s['groups'].get(status[1],{}).get('prompt_id'),'error':s.get('error')},ensure_ascii=False),flush=True);last=status
  sf.close();c.close()
  if s['status'] in {'error','canceled'} or s['status'].startswith('generation_complete'):break
 except Exception as exc:print('watch_reconnect',type(exc).__name__,str(exc)[:180],flush=True)
 time.sleep(20)
