from pathlib import Path
import json,time,urllib.request
from websockets.sync.client import connect
RUN=Path('/root/minimax-node/outputs/runtime/dancer276-final-768p50-20261107')
while True:
 try:
  s=json.loads((RUN/'state.json').read_text());label=s.get('active_group')
  if s['status']=='error' or s['status'].startswith('generation_complete'):break
  if not label:time.sleep(3);continue
  prompt=s['groups'][label].get('prompt_id')
  with connect('ws://127.0.0.1:8188/ws?clientId=dancer276-final50-'+label,proxy=None,max_size=16*1024*1024) as ws:
   while True:
    new=json.loads((RUN/'state.json').read_text())
    if new.get('active_group')!=label or new['status']!='running':break
    try:r=ws.recv(timeout=5)
    except TimeoutError:continue
    if not isinstance(r,str):continue
    e=json.loads(r);d=e.get('data',{})
    if e['type'] in ['progress','executing','h3_stage'] and d.get('prompt_id') in [None,prompt]:
     p=RUN/'progress.tmp';p.write_text(json.dumps({'label':label,'prompt_id':prompt,'event':e,'time':time.time()}));p.replace(RUN/'progress.json')
 except Exception as exc:print(type(exc).__name__,str(exc)[:150],flush=True);time.sleep(5)
