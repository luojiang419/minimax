"""任务363的隔离 HTTP 客户端/服务器夹具；不导入生成后端或模型。"""
import json
import os
from pathlib import Path
import sys
import time
import uuid
import threading
import copy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
import uvicorn

from app.lan import install_lan
import app.prompt_optimizer as optimizer

root = Path(sys.argv[1])
port = int(sys.argv[2])
root.mkdir(parents=True, exist_ok=True)
app = FastAPI()
jobs = {}
events = []
legacy = []
lose_ack = False
legacy_compute = False
lose_submission = False
VIDEO=Path(os.environ['MINIMAX_LAN_TEST_VIDEO']).read_bytes()


class FakeJobs:
    def list_active_jobs(self):
        return [row for row in jobs.values() if row.get('kind','video')=='video' and time.time() - row['created_at'] < 1.6 and row['status'] != 'canceled']


    def forget_transferred(self, job_id):
        jobs.pop(job_id, None)


class FakeImages:
    directory=root/'images'
    images={}
    def list(self,table):
        return list(self.images.values()) if table=='images' else [row for row in jobs.values() if row.get('kind')=='image' and row['status']!='completed']
    def save(self,table,item):
        self.images[item['id']]=item


class FakeClone:
    lock=threading.RLock()
    _control=lock
    tasks={}
    def folder(self,identifier):
        return root/'clone'/identifier
    def asset(self,identifier):
        return json.loads((self.folder(identifier)/'asset.json').read_text(encoding='utf-8'))
    def get(self,identifier):
        return copy.deepcopy(self.tasks[identifier])
    def _discard_task_locked(self,identifier):
        self.tasks.pop(identifier,None)


images=FakeImages()
clone=FakeClone()


def optimize(request):
    events.append({'type': 'assistant', 'request': request})
    time.sleep(.2)
    return {'prompt': root.name + ': ' + request.get('prompt', ''),
            'plan': {}, 'optimizer': {'source': 'assistant', 'model': root.name}}


optimizer.optimize_preferred_prompt = optimize
def chat_completion(provider,key):
    def complete(stage,body,multimodal):
        events.append({'type':'chat','provider':provider['id']})
        return root.name+': server chat'
    return complete
optimizer._provider_completion=chat_completion
import app.image_prompt_optimizer as image_optimizer
def optimize_image(prompt,references,**options):
    events.append({'type':'image-assistant','references':len(references),'mask':bool(options.get('mask'))})
    return {'prompt':root.name+': '+prompt,'reference_map':[],
            'optimizer':{'source':'assistant','model':root.name}}
image_optimizer.optimize_image_prompt=optimize_image


@app.get('/api/node-info')
def node_info():
    return {'api': 'minimax-compute-node', 'version': 1}


@app.get('/api/status')
def status():
    return {'ready': True, 'queue': {'running_count': len(FakeJobs().list_active_jobs()), 'queued_count': 0}}


@app.get('/api/config')
def generation_config():
    return {'resolutions':['0.2MP 16:9 - 608x352'],
            'defaults':{'resolution':'0.2MP 16:9 - 608x352','duration':2,'steps':8},
            'acceleration_mode':'standard'}


@app.post('/api/upscale')
def upscale(payload:dict):
    identifier=uuid.uuid4().hex
    filename=Path(payload['filename']).stem+'-2x.mp4'
    (root/'outputs/web'/filename).write_bytes(VIDEO)
    row={'task_id':identifier,'kind':'upscale','status':'running','created_at':time.time(),'name':filename,'output':'/outputs/'+filename}
    row['delay']=payload.get('_fixture_delay', 1.6)
    events.append({'type':'upscale','id':identifier})
    jobs[identifier]=row
    return {'task_id':identifier,'status':'running'}


@app.get('/api/upscale/{identifier}')
def upscale_status(identifier):
    row=jobs.get(identifier)
    if row is None: raise HTTPException(404, '超分任务不存在')
    if time.time()-row['created_at']>row['delay']:row['status']='done'
    return row


@app.post('/test/forget-upscales')
def forget_upscales():
    for identifier in [key for key, row in jobs.items() if row.get('kind') == 'upscale']:
        jobs.pop(identifier)
    return {'ok': True}


@app.post('/api/generate')
def generate(payload: dict):
    identifier = str(uuid.uuid4()) if legacy_compute else payload.get('request_id') or str(uuid.uuid4())
    row = {'id': identifier, 'status': 'running', 'created_at': time.time(), 'prompt': payload['prompt'],
           'output': '/outputs/' + identifier + '.mp4'}
    if payload.get('_fixture_unsafe'):
        row.update(localPath='C:/not-a-real-private-file.png',clientLocal=True,cloud=True)
    if payload.get('_fixture_upscale'):
        row['upscale']={'status':'running'}
        row['upscale_due']=time.time()+4
    jobs[identifier] = row
    events.append({'type': 'generate', 'id': identifier})
    directory = root / 'outputs/web'
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (identifier + '.mp4')).write_bytes(VIDEO)
    return row


@app.get('/api/jobs/{identifier}')
def job(identifier):
    row = jobs.get(identifier)
    if row is None:
        raise HTTPException(404, '任务不存在')
    if time.time() - row['created_at'] > 1.6 and row['status'] != 'canceled':
        row['status'] = 'done'
    if row.get('upscale_due') and time.time()>row['upscale_due']:
        filename=identifier+'-2x.mp4'
        (root/'outputs/web'/filename).write_bytes(VIDEO)
        row['upscale']={'status':'done','output':'/outputs/'+filename}
    return row


@app.post('/api/image-studio/jobs')
def generate_image(payload:dict):
    identifier=uuid.uuid4().hex
    row={'id':identifier,'kind':'image','status':'running','created_at':time.time(),'prompt':payload['prompt'],
         'total':payload.get('n',1),'images':[]}
    jobs[identifier]=row
    row['_partial']=bool(payload.get('_fixture_partial_cancel'))
    events.append({'type':'generate','kind':'image','id':identifier})
    return row


@app.get('/api/image-studio/jobs/{identifier}')
def image_job(identifier):
    row=jobs.get(identifier)
    if row is None:
        raise HTTPException(404, '图片任务不存在')
    if time.time()-row['created_at']>1.6 and row['status'] not in {'completed','canceled','failed'}:
        row['status']='canceled' if row['_partial'] else 'completed'
        images.directory.mkdir(parents=True,exist_ok=True)
        import base64
        png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        for _ in range(row['total']-1 if row['_partial'] else row['total']):
            image_id=uuid.uuid4().hex
            item={'id':image_id,'job_id':identifier,'width':1,'height':1,'prompt':row['prompt'],'created_at':time.time(),
                  'url':f'/api/image-studio/images/{image_id}/file','filename':image_id+'.png','media_type':'image'}
            item.update(localPath='C:/not-a-real-private-file.png',clientLocal=True)
            (images.directory/(image_id+'.png')).write_bytes(png)
            images.save('images',item);row['images'].append(item)
    return row


@app.post('/api/generation-providers/image/jobs',status_code=202)
def provider_image(payload:dict):
    return generate_image(payload)


@app.get('/api/image-studio/jobs')
def image_jobs():
    return {'jobs':[row for row in jobs.values() if row.get('kind')=='image']}


@app.get('/api/image-studio/images')
def image_list():
    return {'images':list(images.images.values())}


@app.get('/api/image-studio/images/{identifier}/file')
def image_file(identifier):
    return FileResponse(images.directory/(identifier+'.png'))


@app.delete('/api/image-studio/images/{identifier}')
def image_delete(identifier):
    images.images.pop(identifier,None)
    (images.directory/(identifier+'.png')).unlink(missing_ok=True)
    return {'deleted':True}


@app.post('/api/clone/tasks/generate')
def generate_clone(payload:dict):
    identifier=uuid.uuid4().hex
    raw=generate({**payload,'request_id':identifier})
    jobs.pop(identifier,None)
    row={**raw,'kind':'generate','request':payload,'result':{'video':raw['output']}}
    clone.tasks[identifier]=row
    return row


@app.get('/api/clone/tasks/{identifier}')
def clone_task(identifier):
    row=clone.tasks[identifier]
    if time.time()-row['created_at']>1.6:row['status']='done'
    return row


@app.get('/api/clone/tasks')
def clone_tasks():
    return {'items':list(clone.tasks.values()),'paused':False}


@app.delete('/api/jobs/{identifier}')
def cancel(identifier):
    jobs[identifier]['status'] = 'canceled'
    return jobs[identifier]


@app.get('/api/jobs')
def active():
    return {'items': FakeJobs().list_active_jobs()}


@app.get('/api/job-history')
def history():
    items = [row for row in jobs.values() if row.get('kind', 'video') == 'video']
    return {'items': items, 'total': len(items)}


@app.delete('/api/job-history/failed')
def clear_history():
    deleted = [key for key, row in jobs.items() if row['status'] in {'canceled', 'error'}]
    for key in deleted:
        del jobs[key]
    return {'deleted_ids': deleted, 'deleted_count': len(deleted)}


@app.get('/api/works/page')
def works(offset:int=0,limit:int=24,media_type:str='video',order:str='desc'):
    values=[] if media_type=='image' else sorted(legacy,key=lambda item:item['created_at'],reverse=order!='asc')
    return {'items':values[offset:offset+limit],'total':len(values),'has_more':offset+limit<len(values)}


@app.delete('/api/works/{identifier}')
def delete_work(identifier):
    filename=identifier.removeprefix('file:') if identifier.startswith('file:') else identifier+'.mp4'
    (root / 'outputs/web' / filename).unlink(missing_ok=True)
    events.append({'type': 'delete', 'id': identifier})
    return {'deleted': True}


@app.get('/outputs/{filename}')
def file(filename):
    return FileResponse(root / 'outputs/web' / filename)


@app.get('/api/reference-input/{relative:path}')
def reference(relative):
    return FileResponse(root / 'input' / relative)


@app.get('/test/events')
def all_events():
    return events


@app.get('/api/test-forward')
def forwarded_headers(request:Request):
    return {key:request.headers.get(key) for key in ['authorization','cookie','x-minimax-cluster-key']}


@app.post('/test/busy')
def become_busy():
    jobs['busy']={'id':'busy','status':'running','created_at':time.time()+60}
    return {'busy':True}


@app.delete('/test/busy')
def become_idle():
    jobs.pop('busy',None)
    return {'busy':False}


@app.post('/test/legacy-compute')
def use_legacy_compute(payload:dict):
    global legacy_compute, lose_submission
    legacy_compute = True
    lose_submission = payload.get('lose_submission', False)
    return {'enabled': True}


@app.post('/api/comfy/start')
def start_comfy():
    events.append({'type': 'comfy-start'})
    return {'started': True}


@app.post('/test/legacy')
def legacy_works(payload:dict):
    legacy[:]=[{'id':'legacy-'+str(index),'filename':f'legacy-{index}.mp4','media_type':'video','created_at':index+1} for index in range(payload['count'])]
    return {'count':len(legacy)}


@app.post('/test/image-optimize')
def optimize_images(payload:dict):
    import base64
    return runtime.assistants.optimize_image(payload['prompt'],[base64.b64decode(payload['reference'])],
        {'width':1,'height':1,'mask':None})


@app.post('/test/lose-ack')
def lose_confirmation(payload:dict):
    global lose_ack
    lose_ack=payload['enabled']
    return {'enabled':lose_ack}


@app.post('/test/offline-server')
def offline_server(payload:dict):
    runtime.config.save({'server':{**runtime.config.data['server'],'device_id':'offline-fixture','base_url':payload['base_url']}})
    return {'updated':True}


@app.get('/ui/{path:path}')
def ui_asset(path: str):
    return FileResponse(Path(__file__).resolve().parents[1] / 'desktop-workbench/src' / path)


@app.get('/test/layout')
def layout():
    from fastapi.responses import HTMLResponse
    return HTMLResponse('''<!doctype html><html><head><meta charset="utf-8"><style>
      body{margin:20px;background:#1b1b1b;color:#f0eee9;font-family:Microsoft YaHei UI}
      #minimax-plan{max-width:1260px;margin:auto}[data-setting-pane="works-storage"],[data-setting-pane="upload-cache"]{display:none}
      </style></head><body><div id="minimax-plan"><section class="active" data-setting-pane="lan"></section>
      <section data-setting-pane="works-storage"></section><section data-setting-pane="upload-cache"></section></div>
      <script type="module">import{bindLanSettings}from'/ui/lan-settings.js';
      import{lanAssistantProviders,lanAssistantCommand}from'/ui/lan-client.js';
      window.ui=bindLanSettings(document.querySelector('#minimax-plan'),{base:()=>location.origin,prepare:async()=>{},
        onChange:async state=>{window.MinimaxLan=state},invoke:async()=>{},showGroup:()=>{},showWorks:()=>{}});
      window.providers=()=>lanAssistantProviders(location.origin);
      window.assistant=(name,args)=>lanAssistantCommand(location.origin,name,args);
      await ui.load();window.ready=true;</script></body></html>''')


runtime = install_lan(app, FakeJobs(), root=root, input_dir=root / 'input', output_dir=root / 'outputs/web',image_studio=images,clone_manager=clone,
    busy_extra=lambda:any((row.get('upscale')or{}).get('status')=='running' and time.time()<row.get('upscale_due',0) for row in jobs.values()))
from app.works_batch import install_routes as install_batches
install_batches(app,FakeJobs(),root/'outputs/web',upscale,upscale_status)
@app.middleware('http')
async def interrupted_confirmation(request,call_next):
    from fastapi.responses import JSONResponse
    global lose_ack, lose_submission
    path = request.url.path
    if legacy_compute:
        if path == '/api/lan/info':
            return JSONResponse({'detail': 'Not Found'}, status_code=404)
        # 旧版夹具直接执行生成接口，跳过现代局域网调度中间件。
        request.scope['headers'] = [*request.scope['headers'], (b'x-minimax-lan-execute', runtime.internal_key.encode())]
    response=await call_next(request)
    if lose_submission and request.method == 'POST' and path == '/api/generate' and response.status_code == 200:
        lose_submission = False
        return JSONResponse({'detail': '模拟已提交但生成回包丢失'}, status_code=503)
    if lose_ack and request.method=='POST' and request.url.path.startswith('/api/lan/worker/confirm/') and response.status_code==200:
        lose_ack=False
        return JSONResponse({'detail':'模拟已删除但确认回包丢失'},status_code=503)
    return response
uvicorn.run(app, host='127.0.0.1', port=port, log_level='error')
