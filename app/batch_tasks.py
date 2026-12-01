"""服务端持久化批量任务：稳定素材绑定、逐条优化、真实 H3 入队与归档。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict,is_dataclass
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

from fastapi import File,Form,HTTPException,Request,UploadFile
from fastapi.responses import FileResponse
from PIL import Image,ImageOps
from starlette.background import BackgroundTask

from .prompt_optimizer import optimize_preferred_prompt

FINAL={'done','error','canceled'}
ITEM_FINAL={'completed','failed','canceled'}

def safe_name(value,*,limit=140):
    if not isinstance(value,str) or not value.strip() or value!=value.strip() or len(value)>limit or re.search(r'[\\/:*?"<>|\x00-\x1f]',value) or value.endswith('.') or value in {'.','..'} or re.match(r'^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)',value,re.I):
        raise ValueError('名称包含不支持的路径字符、保留名称或长度无效')
    return value

def atomic_json(path,value):
    temporary=path.with_name(path.name+'.new')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(temporary,path)

def record(job):return asdict(job) if is_dataclass(job) else dict(job)

def copy_limited(source,target,limit):
    size=0;source.seek(0)
    with target.open('wb') as stream:
        while chunk:=source.read(1024*1024):
            size+=len(chunk)
            if size>limit:raise ValueError('上传文件超过允许大小')
            stream.write(chunk)
    if not size:raise ValueError('上传文件为空')
    return size

def checked_prompt(prompt,references):
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>7000:raise ValueError('AI 未返回有效提示词，或超过 7000 字符')
    found=re.findall(r'<(Picture|Video|Audio)\s+(\d+)>',prompt)
    expected={('Picture',str(i+1)) for i in range(len(references))}
    if any(tag not in expected for tag in found):raise ValueError('优化提示词包含不存在的参考素材引用')
    if any(f'<Picture {i+1}>' not in prompt for i in range(len(references))):raise ValueError('优化提示词遗漏已匹配的参考图')
    return prompt.strip()

class BatchTasks:
    def __init__(self,jobs,*,root,output_dir,input_dir,optimize=optimize_preferred_prompt,poll_seconds=1,ensure_backend=lambda:None,recover=True,lan_runtime=lambda:None):
        self.jobs=jobs;self.root=Path(root);self.output_dir=Path(output_dir).resolve();self.input_dir=Path(input_dir).resolve()
        self.directory=self.root/'outputs/批量任务';self.directory.mkdir(parents=True,exist_ok=True)
        self.database=self.root/'outputs/batch-tasks.sqlite3';self.lock=threading.RLock();self.optimize=optimize;self.poll_seconds=poll_seconds
        self.lan_runtime=lan_runtime;self.ensure_backend=ensure_backend;self.closing=threading.Event();self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='batch-tasks');self.futures={}
        with self.connect() as db:db.execute('CREATE TABLE IF NOT EXISTS batches (id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, data TEXT NOT NULL)')
        if recover:self.recover()

    def generation_job(self, identifier, *, cancel=False):
        lan = self.lan_runtime()
        task = lan.store.get('tasks', identifier) if lan else None
        if task:
            return lan.broker.cancel(identifier) if cancel else lan.broker.present(task)
        return self.jobs.cancel(identifier) if cancel else self.jobs.get(identifier)

    def submit_generation(self, batch, payload, identifier):
        lan = self.lan_runtime()
        if lan and lan.config.data['server_enabled']:
            return lan.broker.create('video', {**payload, 'request_id': identifier, 'assistant_prepared': True},
                                     batch.get('lan_owner') or lan.owner())
        self.ensure_backend()
        return self.jobs.create(payload, request_id=identifier)

    def generated_file(self, job):
        if job.get('lan'):
            lan = self.lan_runtime()
            work = lan.broker.video_work(job)
            source = lan.storage.work_file(work) if work else None
        else:
            url = unquote(str(job.get('output', ''))).replace('\\', '/')
            if not url.startswith('/outputs/'):
                raise ValueError('生成结果路径无效')
            source = (self.output_dir / url[len('/outputs/'):]).resolve()
            if not source.is_relative_to(self.output_dir):
                raise ValueError('生成视频路径不在输出目录')
        if source is None or not source.is_file():
            raise ValueError('生成视频文件不存在')
        return source

    def recover(self):
        for batch in self.list(full=True):
            if batch['status'] in {'running','stopping'}:self.schedule(batch['id'])

    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.database,timeout=30)
        try:
            with db:yield db
        finally:db.close()

    def _get(self,identifier):
        with self.connect() as db:row=db.execute('SELECT data FROM batches WHERE id=?',(identifier,)).fetchone()
        if not row:raise KeyError(identifier)
        return json.loads(row[0])

    def find(self,request_id):
        with self.connect() as db:row=db.execute('SELECT id FROM batches WHERE request_id=?',(str(uuid.UUID(request_id)),)).fetchone()
        if not row:raise KeyError(request_id)
        return self.get(row[0])

    def _save(self,batch):
        batch['updated_at']=time.time()
        with self.connect() as db:db.execute('INSERT INTO batches VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',(batch['id'],batch['request_id'],json.dumps(batch,ensure_ascii=False)))
        atomic_json(self.folder(batch)/'批次信息.json',batch)

    def folder(self,batch):
        path=(self.directory/batch['folder']).resolve()
        if path.parent!=self.directory.resolve():raise ValueError('批次目录无效')
        return path

    def list(self,full=False):
        with self.lock,self.connect() as db:rows=[json.loads(row[0]) for row in db.execute('SELECT data FROM batches ORDER BY rowid DESC')]
        return rows if full else [{key:batch[key] for key in ('id','name','status','created_at','updated_at','folder')}|{'total':len(batch['items']),'completed':sum(item['status']=='completed' for item in batch['items'])} for batch in rows[:100]]

    def get(self,identifier):
        with self.lock:batch=self._get(identifier)
        batch['directory']=str(self.folder(batch));batch['total']=len(batch['items']);batch['completed']=sum(i['status']=='completed' for i in batch['items'])
        for item in batch['items']:
            if item.get('job_id'):
                job=self.generation_job(item['job_id'])
                if job:
                    state=record(job);item['progress']=state.get('progress',0);item['message']=state.get('message','')
        return batch

    def validate(self,metadata):
        if not isinstance(metadata,dict):raise ValueError('批次数据必须是对象')
        request_id=str(uuid.UUID(str(metadata.get('request_id',''))));name=safe_name(metadata.get('name'),limit=70)
        assets=metadata.get('assets');items=metadata.get('items');settings=metadata.get('settings');text=metadata.get('document_text')
        if not isinstance(text,str) or not text.strip() or len(text)>160000:raise ValueError('需求文档为空或过长')
        if not isinstance(assets,list) or not 1<=len(assets)<=1000 or not isinstance(items,list) or not 1<=len(items)<=300:raise ValueError('批次图片或需求数量无效')
        if not isinstance(settings,dict):raise ValueError('缺少统一生成参数')
        from .h3_workflow import RESOLUTION_PRESETS
        resolution=settings.get('resolution');duration=settings.get('duration');steps=settings.get('steps');mode=settings.get('imageMode','reference')
        if resolution not in RESOLUTION_PRESETS or isinstance(duration,bool) or not isinstance(duration,(int,float)) or not 1<=duration<=15 or type(steps) is not int or steps<1 or steps>10000 or mode not in {'reference','first-frame'}:raise ValueError('统一生成参数无效')
        identities=set()
        for asset in assets:
            if not isinstance(asset,dict) or not isinstance(asset.get('id'),str) or len(asset['id'])>100 or asset['id'] in identities:raise ValueError('素材 ID 无效或重复')
            identities.add(asset['id']);safe_name(asset.get('name'))
        labels=set();used=set();prepared=[];source=' '.join(text.split())
        for item in items:
            if not isinstance(item,dict):raise ValueError('需求条目格式无效')
            label=safe_name(str(item.get('label','')),limit=80)
            if label in labels:raise ValueError('需求编号重复')
            labels.add(label);prompt=item.get('prompt');bindings=item.get('references')
            if not isinstance(prompt,str) or not prompt.strip() or ' '.join(prompt.split()) not in source:raise ValueError(f'需求 {label} 缺少文档原文依据')
            if not isinstance(bindings,list) or not 1<=len(bindings)<=9 or mode=='first-frame' and len(bindings)!=1:raise ValueError('每条需求须绑定 1–9 张参考图，首帧模式只能一张')
            local=set();refs=[]
            for index,binding in enumerate(bindings):
                identifier=binding.get('assetId') if isinstance(binding,dict) else None
                if identifier not in identities or identifier in local:raise ValueError('需求绑定了未知或重复的素材 ID')
                if not isinstance(binding.get('purpose'),str) or not binding['purpose'].strip() or not isinstance(binding.get('documentAlias'),str) or not binding['documentAlias'].strip():raise ValueError('参考图缺少文档称谓或用途')
                local.add(identifier);used.add(identifier);refs.append({'assetId':identifier,'tag':f'<Picture {index+1}>','purpose':binding['purpose'][:2000],'documentAlias':binding['documentAlias'][:300]})
            optimized=item.get('optimized') or ''
            if optimized:optimized=checked_prompt(optimized,refs)
            prepared.append({'key':str(uuid.uuid4()),'label':label,'prompt':prompt,'reason':str(item.get('reason',''))[:10000],'references':refs,'optimized':optimized,'status':'pending','job_id':None,'error':None,'artifacts':{}})
        if used!=identities:raise ValueError('仍有未明确归属的参考图，不能开始批次')
        return request_id,name,assets,prepared,{'resolution':resolution,'duration':duration,'steps':steps,'imageMode':mode,'seed':settings.get('seed','')},text

    def create(self,metadata,uploads,document=None,*,lan_owner=None):
        request_id,name,assets,items,settings,text=self.validate(metadata)
        signature=hashlib.sha256(json.dumps(metadata,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        with self.lock:
            with self.connect() as db:existing=db.execute('SELECT data FROM batches WHERE request_id=?',(request_id,)).fetchone()
            if existing:
                batch=json.loads(existing[0])
                if batch['signature']!=signature:raise ValueError('同一提交标识对应的批次内容已改变，请新建批次')
                return self.get(batch['id'])
            if len(uploads)!=len(assets):raise ValueError('上传图片数量与素材清单不一致')
            identifier=str(uuid.uuid4());folder=name
            if (self.directory/folder).exists():folder=f'{name}-{time.strftime("%Y%m%d-%H%M%S")}-{identifier[:6]}'
            target=self.directory/folder;target.mkdir()
            try:
                for part in ('图片','视频','文档','提示词'): (target/part).mkdir()
                used=set();stored=[];total=0;document_path=None
                for asset,upload in zip(assets,uploads,strict=True):
                    filename=asset['name']
                    if filename.casefold() in used:
                        original=Path(filename);filename=f'{original.stem}-{uuid.uuid4().hex[:8]}{original.suffix}'
                    used.add(filename.casefold());destination=target/'图片'/filename
                    total+=copy_limited(upload,destination,20*1024*1024)
                    if total>1024*1024*1024:raise ValueError('单批次参考图片总量超过 1GB，请拆分批次')
                    with Image.open(destination) as image:
                        if image.format not in {'JPEG','PNG','WEBP','GIF','BMP','AVIF'}:raise ValueError('参考图格式不支持')
                        image.verify()
                    # 实际入队时再按稳定 ID 将归档图片放入 ComfyUI 输入目录。
                    with destination.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
                    stored.append({'id':asset['id'],'name':asset['name'],'path':f'图片/{filename}','sha256':digest})
                if document:
                    filename=safe_name(document[0]);(target/'文档/原始文件').mkdir();document_path=f'文档/原始文件/{filename}'
                    copy_limited(document[1],target/document_path,32*1024*1024)
                (target/'文档/需求原文.txt').write_text(text,encoding='utf-8')
                for item in items:
                    (target/'提示词'/f'{item["label"]}-原始需求.txt').write_text(item['prompt'],encoding='utf-8')
                    if item['optimized']:(target/'提示词'/f'{item["label"]}-优化提示词.txt').write_text(item['optimized'],encoding='utf-8')
                batch={'schema':'studio.batch-tasks/v1','id':identifier,'request_id':request_id,'signature':signature,'name':name,'folder':folder,'created_at':time.time(),'updated_at':time.time(),'status':'running' if metadata.get('auto_start') is True else 'ready','settings':settings,'document_text':text,'document_path':document_path,'assets':stored,'items':items,'error':None}
                if lan_owner:batch['lan_owner']=lan_owner
                self._save(batch)
            except Exception:
                with self.connect() as db:db.execute('DELETE FROM batches WHERE id=?',(identifier,))
                if target.resolve().parent==self.directory.resolve():shutil.rmtree(target)
                raise
        if batch['status']=='running':self.schedule(identifier)
        return self.get(identifier)

    def schedule(self,identifier):
        with self.lock:
            previous=self.futures.get(identifier)
            if previous is None or previous.done():
                future=self.pool.submit(self._run,identifier);self.futures[identifier]=future
                def finished(_future):
                    if not self.closing.is_set() and self._get(identifier)['status'] in {'running','stopping'}:self.schedule(identifier)
                future.add_done_callback(finished)

    def control(self,identifier,action):
        if action not in {'start','pause','resume','stop','retry'}:raise ValueError('批次操作无效')
        with self.lock:
            batch=self._get(identifier)
            if action in {'start','resume','retry'}:
                if action=='retry':
                    for item in batch['items']:
                        if item['status'] in {'failed','canceled'}:
                            item.update(status='pending',job_id=None,error=None,retry=item.get('retry',0)+1)
                if batch['status']=='completed':return self.get(identifier)
                batch['status']='running';batch['error']=None
            elif action=='pause':
                if batch['status']=='running':batch['status']='paused'
            elif action=='stop':
                if batch['status']=='completed':return self.get(identifier)
                if batch['status'] in {'running','paused','ready','partial_failed'}:batch['status']='stopping'
                future=self.futures.get(identifier)
                if not (future and future.running()) and not any(item.get('job_id') and item['status'] not in ITEM_FINAL for item in batch['items']):
                    batch['status']='stopped'
                    for item in batch['items']:
                        if item['status'] not in ITEM_FINAL:item['status']='canceled'
            self._save(batch)
        if action in {'start','resume','retry','stop'}:self.schedule(identifier)
        return self.get(identifier)

    def _update(self,identifier,key=None,**changes):
        with self.lock:
            batch=self._get(identifier);target=next(item for item in batch['items'] if item['key']==key) if key else batch
            target.update(changes);self._save(batch)
            return batch

    def _payload(self,batch,item):
        assets={asset['id']:asset for asset in batch['assets']};manifest=[];images=[];inputs=[];folder=self.folder(batch)
        reference_dir=self.input_dir/'h3_refs';reference_dir.mkdir(parents=True,exist_ok=True)
        for index,binding in enumerate(item['references']):
            asset=assets[binding['assetId']];path=folder/asset['path'];name=f'batch-{batch["id"]}-{hashlib.sha256(asset["id"].encode()).hexdigest()[:16]}.png';input_path=reference_dir/name
            with Image.open(path) as source:
                image=ImageOps.exif_transpose(source).convert('RGB');image.save(input_path,format='PNG');image.thumbnail((1536,1536));buffer=BytesIO();image.save(buffer,format='JPEG',quality=86)
            inputs.append('h3_refs/'+name);entry={'id':asset['id'],'name':asset['name'],'kind':'Picture','tag':f'<Picture {index+1}>','number':index+1}
            if batch['settings']['imageMode']=='first-frame':entry['role']='first_frame'
            manifest.append(entry);images.append({'tag':entry['tag'],'name':entry['name'],'dataUrl':'data:image/jpeg;base64,'+base64.b64encode(buffer.getvalue()).decode()})
        mapping='\n'.join(f'{entry["tag"]} = {entry["name"]}（文档称谓：{binding["documentAlias"]}；用途：{binding["purpose"]}）' for entry,binding in zip(manifest,item['references'],strict=True))
        mode='keyframes' if batch['settings']['imageMode']=='first-frame' else 'references'
        request={'prompt':f'原始需求：\n{item["prompt"]}\n匹配依据及共享要求：\n{item["reason"]}\n已确定的引用对应关系：\n{mapping}\n按上述对应关系理解图1、图2等原文称谓，不把“图123”理解为第123张图。保留全部用户要求，引用全部已分配图片，不交换图片用途。','mode':mode,'duration':batch['settings']['duration'],'assets':f'目标分辨率：{batch["settings"]["resolution"]}\n{mapping}','manifest':manifest,'images':images,'videoFrames':[]}
        payload={key:batch['settings'][key] for key in ('resolution','duration','steps','seed')}
        payload.update(mode=mode,reference_model='ref2va' if mode=='references' else 'fl2va',user_brief=item['prompt'],prompt_plan={'batch_id':batch['id'],'batch_item_id':item['key'],'reference_bindings':item['references'],'manifest':manifest})
        if mode=='keyframes':payload['first_frame']=inputs[0]
        else:payload['reference_images']=inputs
        return payload,request

    def _archive(self,identifier,item,job):
        with self.lock:batch=self._get(identifier)
        folder=self.folder(batch);source=self.generated_file(job)
        destination=folder/'视频'/f'{item["label"]}{source.suffix.lower()}'
        temporary=destination.with_name(destination.name+'.new');shutil.copy2(source,temporary);os.replace(temporary,destination)
        with destination.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
        self._update(identifier,item['key'],status='completed',error=None,actual_settings={key:job.get(key) for key in ('resolution','duration','steps','seed','reference_model','acceleration_mode')},artifacts={'video':f'视频/{destination.name}','source_output':job['output'],'sha256':digest,'bytes':destination.stat().st_size})

    def _run(self,identifier):
        try:
            while not self.closing.is_set():
                with self.lock:batch=self._get(identifier)
                active=next((item for item in batch['items'] if item.get('job_id') and item['status'] not in ITEM_FINAL),None)
                if active:
                    job=self.generation_job(active['job_id'])
                    if not job:
                        if batch['status']=='stopping':self._update(identifier,active['key'],status='canceled');continue
                        if batch['status']=='paused':return
                        if active['status']=='submitting':
                            payload,_=self._payload(batch,active);payload['prompt']=checked_prompt(active['optimized'],active['references']);job=self.submit_generation(batch,payload,active['job_id'])
                        else:self._update(identifier,active['key'],status='failed',error='生成记录丢失，请核对后手动重试');continue
                    job=record(job)
                    if batch['status']=='stopping' and job['status'] not in FINAL:
                        job=record(self.generation_job(active['job_id'],cancel=True))
                    if job['status']=='done':self._archive(identifier,active,job)
                    elif job['status'] in {'error','canceled'}:self._update(identifier,active['key'],status='canceled' if job['status']=='canceled' else 'failed',error=str(job.get('error') or job.get('message') or '生成失败'))
                    else:self.closing.wait(self.poll_seconds)
                    continue
                if batch['status']=='stopping':
                    for item in batch['items']:
                        if item['status'] not in ITEM_FINAL:self._update(identifier,item['key'],status='canceled')
                    self._update(identifier,status='stopped');return
                if all(item['status'] in ITEM_FINAL for item in batch['items']):
                    self._update(identifier,status='partial_failed' if any(i['status']!='completed' for i in batch['items']) else 'completed');return
                if batch['status']!='running':return
                item=next((item for item in batch['items'] if item['status'] not in ITEM_FINAL),None)
                if item is None:
                    self._update(identifier,status='partial_failed' if any(i['status']!='completed' for i in batch['items']) else 'completed');return
                try:
                    self._update(identifier,item['key'],status='optimizing',error=None)
                    payload,request=self._payload(batch,item)
                    prompt=item.get('optimized')
                    if not prompt:
                        optimized=self.optimize(request)
                        if optimized.get('optimizer',{}).get('source')!='assistant':raise RuntimeError(optimized.get('optimizer',{}).get('warning') or 'AI 助手没有实际完成优化，请检查助手配置')
                        prompt=optimized.get('prompt')
                    prompt=checked_prompt(prompt,item['references'])
                    (self.folder(batch)/'提示词'/f'{item["label"]}-优化提示词.txt').write_text(prompt,encoding='utf-8')
                    self._update(identifier,item['key'],optimized=prompt,status='prepared')
                    with self.lock:current=self._get(identifier)
                    if current['status']!='running':continue
                    self._update(identifier,item['key'],status='starting')
                    # 先持久化确定的 job_id，再入队；崩溃后按同一 ID 查询，避免重复生成。
                    job_id=str(uuid.uuid5(uuid.UUID(identifier),item['key']+':'+str(item.get('retry',0))))
                    payload['prompt']=prompt
                    with self.lock:
                        current=self._get(identifier)
                        if current['status']!='running':continue
                        row=next(i for i in current['items'] if i['key']==item['key']);row.update(job_id=job_id,status='submitting');self._save(current)
                        self.submit_generation(current,payload,job_id)
                        row['status']='generating';self._save(current)
                except Exception as error:self._update(identifier,item['key'],status='failed',error=str(error)[:3000])
        except Exception as error:self._update(identifier,status='partial_failed',error=str(error)[:3000])

    def file(self,identifier,relative):
        with self.lock:batch=self._get(identifier)
        folder=self.folder(batch).resolve();path=(folder/relative).resolve()
        if not path.is_relative_to(folder) or not path.is_file() or path.name.endswith('.new'):raise ValueError('文件不存在或不属于当前批次')
        return path

    def export(self,identifier):
        with self.lock:
            batch=self._get(identifier);folder=self.folder(batch);directory=self.directory/'.exports';directory.mkdir(exist_ok=True)
            path=directory/f'{identifier}-{uuid.uuid4().hex}.zip'
        with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
            for file in folder.rglob('*'):
                if file.is_file() and not file.name.endswith('.new') and not file.is_symlink():archive.write(file,f'{batch["folder"]}/{file.relative_to(folder).as_posix()}')
        return path

    def busy(self):return any(batch['status'] in {'running','stopping'} for batch in self.list(full=True))
    def close(self):self.closing.set();self.pool.shutdown(wait=False,cancel_futures=True)

def install_routes(app,jobs,*,root,output_dir,input_dir,optimize=optimize_preferred_prompt):
    def ensure_backend():
        comfy=getattr(jobs,'_comfy',None)
        if comfy:
            from .managed_service import manually_stopped
            if getattr(comfy,'_managed_service',None) and manually_stopped(Path(root)):jobs.request_backend_start()
            control=getattr(comfy,'_managed_service',None)
            if control and control.state.get('action')=='start' and control.future and not control.future.done():control.future.result(timeout=700)
            comfy.ensure_running()
    from .batch_versions import VersionedBatchTasks
    manager=VersionedBatchTasks(jobs,root=root,output_dir=output_dir,input_dir=input_dir,optimize=optimize,ensure_backend=ensure_backend,recover=False,
                                lan_runtime=lambda:getattr(app.state,'lan',None))
    app.state.batch_tasks=manager
    def access(request):
        from .qwen_keys import public_request
        if public_request(request):raise HTTPException(404,'接口不存在')
    def invoke(call):
        try:return call()
        except KeyError as error:raise HTTPException(404,'批次不存在') from error
        except (ValueError,TypeError,OSError) as error:raise HTTPException(400,str(error)) from error

    @app.get('/api/batch-tasks/capabilities')
    def capabilities(request:Request):access(request);return {'schema':'studio.batch-tasks/v1','max_images_per_item':9,'persistent':True,'versions':True,'drafts':True}
    @app.get('/api/batch-tasks')
    def listing(request:Request):access(request);return {'items':manager.list()}
    @app.post('/api/batch-tasks/plan')
    def plan(request:Request,payload:dict):
        access(request)
        from .assistant_settings import load_assistant_settings
        from .prompt_optimizer import load_assistant_providers
        from .browser_settings import assistant_request
        if not load_assistant_settings()['enabled']:raise HTTPException(409,'请先启用 AI 助手')
        messages=payload.get('messages')
        if not isinstance(messages,list) or not 1<=len(messages)<=40 or any(not isinstance(item,dict) or item.get('role')!='user' or not isinstance(item.get('content'),str) or len(item['content'].encode())>32000 for item in messages):raise HTTPException(400,'批次文档消息无效或过长')
        providers=load_assistant_providers();failures=[]
        for provider in providers:
            try:
                result=assistant_request('chat_assistant_api',{'request':{'baseUrl':provider['baseUrl'],'apiKey':'','providerId':provider['id'],'apiType':provider['apiType'],'model':provider['defaultModel'],'purpose':'batch-reference-plan','messages':messages}},Path(root))
                return {'text':result}
            except (ValueError,RuntimeError) as error:failures.append(str(error))
        raise HTTPException(400,'AI 匹配失败：'+('; '.join(failures) or '未配置可用 AI 助手'))
    @app.get('/api/batch-tasks/by-request/{request_id}')
    def find(request_id:str,request:Request):access(request);return invoke(lambda:manager.find(request_id))
    @app.post('/api/batch-tasks')
    def create(request:Request,metadata:str=Form(...),images:list[UploadFile]=File(default=[]),document:UploadFile|None=File(None)):
        access(request)
        if len(metadata)>4000000:raise HTTPException(413,'批次信息过大')
        lan = manager.lan_runtime()
        owner = lan.session(request) if lan else None
        return invoke(lambda:manager.create(json.loads(metadata),[image.file for image in images],
                                            (document.filename,document.file) if document and document.filename else None,
                                            lan_owner=owner))
    @app.post('/api/batch-tasks/{identifier}/draft')
    def save_draft(identifier:str,request:Request,metadata:str=Form(...),images:list[UploadFile]=File(default=[]),document:UploadFile|None=File(None)):
        access(request)
        if len(metadata)>4000000:raise HTTPException(413,'批次信息过大')
        return invoke(lambda:manager.save_draft(identifier,json.loads(metadata),[image.file for image in images],(document.filename,document.file) if document and document.filename else None))
    @app.post('/api/batch-tasks/{identifier}/enqueue')
    def enqueue(identifier:str,request:Request,payload:dict):access(request);return invoke(lambda:manager.enqueue(identifier,payload))
    @app.get('/api/batch-tasks/{identifier}')
    def status(identifier:str,request:Request):access(request);return invoke(lambda:manager.get(identifier))
    @app.post('/api/batch-tasks/{identifier}/{action}')
    def control(identifier:str,action:str,request:Request):
        access(request)
        service=getattr(app.state,'managed_service',None)
        if action in {'start','resume','retry'} and service and service.state.get('restarting'):raise HTTPException(409,'生成服务正在切换，请等待完成后再继续批次')
        return invoke(lambda:manager.control(identifier,action))
    @app.get('/api/batch-tasks/{identifier}/file')
    def file(identifier:str,path:str,request:Request):
        access(request);target=invoke(lambda:manager.file(identifier,path));return FileResponse(target,filename=target.name)
    @app.get('/api/batch-tasks/{identifier}/archive.zip')
    def download(identifier:str,request:Request):
        access(request);path=invoke(lambda:manager.export(identifier));return FileResponse(path,media_type='application/zip',filename=manager.get(identifier)['folder']+'.zip',background=BackgroundTask(path.unlink,missing_ok=True))
    app.router.add_event_handler('startup',manager.recover)
    app.router.add_event_handler('shutdown',manager.close)
    return manager
