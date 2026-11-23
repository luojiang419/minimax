"""批次草稿与持久化多版本队列；旧批次按需升级，不改写旧成片。"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import time
import uuid
from pathlib import Path

from PIL import Image

from .batch_tasks import BatchTasks, FINAL, ITEM_FINAL, atomic_json, checked_prompt, copy_limited, record, safe_name

SCHEMA='studio.batch-tasks/v2'


def video_stem(label,references):
    slots=[int(ref.get('slot',index+1)) for index,ref in enumerate(references)]
    return label+(f'-P{min(slots)}'+(f'-P{max(slots)}' if min(slots)!=max(slots) else '') if slots else '')


def draft_matches_version(item,version,settings):
    """Compare meaningful inputs, not migration/view revision counters."""
    snapshot=version['snapshot']
    def references(values):
        return [{key:ref.get(key) for key in ('assetId','slot','purpose','documentAlias')} for ref in values]
    def parameters(value):
        result={key:value.get(key) for key in ('resolution','duration','steps','imageMode')}
        result['seed']='' if value.get('seed') in (None,'') else str(value['seed'])
        return result
    return (item['prompt']==snapshot['prompt'] and
            references(item['references'])==references(snapshot['references']) and
            parameters(item.get('settings',settings))==parameters(snapshot['settings']))


class VersionedBatchTasks(BatchTasks):
    def _normalize(self,batch):
        """返回兼容视图；仅在保存草稿/追加版本时落盘升级。"""
        if batch.get('schema')==SCHEMA:return batch
        for index,item in enumerate(batch['items'],1):
            old=copy.deepcopy(item);label=f'任务{index:02}';refs=[]
            for n,binding in enumerate(old['references'],1):
                asset=next(a for a in batch['assets'] if a['id']==binding['assetId'])
                refs.append({**binding,'slot':n,'name':f'{label}-P{n}{Path(asset["name"]).suffix.lower()}','path':asset['path'],'sha256':asset.get('sha256')})
            snapshot={key:old.get(key,'') for key in ('prompt','optimized','reason')}
            snapshot.update(references=refs,settings=copy.deepcopy(batch['settings']),revision=0,label=label)
            version={'key':old['key'],'number':1,'sequence':index,'snapshot':snapshot,'status':old['status'],'job_id':old.get('job_id'),'artifacts':old.get('artifacts',{}),'optimized':old.get('optimized',''),'error':old.get('error'),'progress':100 if old['status']=='completed' else 0,'elapsed_seconds':old.get('elapsed_seconds'),'legacy':True}
            if old.get('actual_settings'):version['actual_settings']=copy.deepcopy(old['actual_settings'])
            requested=bool(old.get('job_id')) or old['status'] in ITEM_FINAL or batch['status'] in {'running','paused','stopping'}
            item.update(label=label,original_label=old['label'],references=refs,revision=0,versions=[version] if requested else [],next_version=2 if requested else 1)
        sequence=max((v['sequence'] for i in batch['items'] for v in i['versions']),default=0)+1
        batch.update(schema=SCHEMA,revision=0,mode='document',submissions={},next_sequence=sequence)
        return batch

    def get(self,identifier):
        with self.lock:batch=self._normalize(self._get(identifier))
        batch['directory']=str(self.folder(batch));batch['total']=len(batch['items']);batch['completed']=0
        for item in batch['items']:
            versions=item['versions']
            for version in versions:
                if version.get('actual_settings',{}).get('seed') is not None:version['actual_settings']['seed']=str(version['actual_settings']['seed'])
                job=self.jobs.get(version.get('job_id')) if version.get('job_id') else None
                if job:
                    state=record(job);version['progress']=100 if version['status']=='completed' else min(99,max(version.get('progress',0),state.get('progress') or 0));version['message']=state.get('message','')
                    version['elapsed_seconds']=state.get('elapsed_seconds') or version.get('elapsed_seconds')
                    if version['status'] not in ITEM_FINAL:
                        with self.lock:
                            current=self._get(identifier)
                            if current.get('schema')==SCHEMA:
                                saved=next(v for i in current['items'] for v in i['versions'] if v['key']==version['key'])
                                if saved['status'] not in ITEM_FINAL and version['progress']>saved.get('progress',0):saved['progress']=version['progress'];self._save(current)
            active=next((v for v in versions if v['status'] not in ITEM_FINAL),None)
            current=[v for v in versions if draft_matches_version(item,v,batch['settings'])]
            done=[v for v in current if v['status']=='completed']
            latest=active or (current[-1] if current else None)
            item['status']=active['status'] if active else 'completed' if done else latest['status'] if latest and latest['status'] in {'failed','canceled'} else 'pending'
            item['progress']=latest.get('progress',0) if latest else 0;item['message']=latest.get('message','') if latest else ''
            item['job_id']=latest.get('job_id') if latest else None
            completed=[v for v in versions if v['status']=='completed']
            item['artifacts']=completed[-1]['artifacts'] if completed else {};item['elapsed_seconds']=completed[-1].get('elapsed_seconds') if completed else None
            item['error']=latest.get('error') if latest else None
            if done:batch['completed']+=1
        batch['version_count']=sum(len(i['versions']) for i in batch['items']);batch['completed_versions']=sum(v['status']=='completed' for i in batch['items'] for v in i['versions'])
        if batch['status'] in {'completed','partial_failed','stopped'}:
            known={a['path']:a.get('sha256') for a in batch['assets']}
            for item in batch['items']:
                for version in item['versions']:
                    for ref in version['snapshot']['references']:
                        if ref.get('path'):known[ref['path']]=ref.get('sha256')
                    artifact=version.get('artifacts',{})
                    if artifact.get('video'):known[artifact['video']]=artifact.get('sha256')
            folder=self.folder(batch);batch['archive_files']=[]
            for path in folder.rglob('*'):
                if not path.is_file() or path.is_symlink() or path.name=='批次信息.json' or path.name.endswith('.new'):continue
                relative=path.relative_to(folder).as_posix()
                if not relative.startswith(('图片/','视频/','文档/','提示词/')):continue
                batch['archive_files'].append({'path':relative,'sha256':known.get(relative) or hashlib.sha256(path.read_bytes()).hexdigest()})
        return batch

    def _payload(self,batch,item):
        aliases={r['assetId']:r.get('name') for r in item['references'] if r.get('name')}
        effective={**batch,'assets':[{**a,'name':aliases.get(a['id']) or a['name']} for a in batch['assets']]}
        compiled=copy.deepcopy(item)
        for ref in item['references']:
            if ref.get('name'):compiled['prompt']=compiled['prompt'].replace('@'+ref['name'],ref['tag'])
        return super()._payload(effective,compiled)

    def list(self,full=False):
        rows=super().list(full=True)
        if full:return rows
        result=[]
        for row in rows[:100]:
            view=self.get(row['id']);result.append({key:view[key] for key in ('id','name','status','created_at','updated_at','folder','total','completed')})
        return result

    def _settings(self,settings):
        # Reuse the existing resolution/duration/steps validation contract.
        from .h3_workflow import RESOLUTION_PRESETS
        if not isinstance(settings,dict):raise ValueError('缺少统一生成参数')
        resolution=settings.get('resolution');duration=settings.get('duration');steps=settings.get('steps');mode=settings.get('imageMode','reference')
        if resolution not in RESOLUTION_PRESETS or isinstance(duration,bool) or not isinstance(duration,(int,float)) or not 1<=duration<=15 or type(steps) is not int or not 1<=steps<=10000 or mode not in {'reference','first-frame'}:raise ValueError('统一生成参数无效')
        return {'resolution':resolution,'duration':duration,'steps':steps,'imageMode':mode,'seed':settings.get('seed','')}

    def _draft(self,metadata,existing=None):
        name=safe_name(metadata.get('name'),limit=70);settings=self._settings(metadata.get('settings'))
        assets=metadata.get('assets',[]);items=metadata.get('items',[]);text=metadata.get('document_text','')
        if not isinstance(text,str) or len(text)>160000 or not isinstance(assets,list) or len(assets)>1000 or not isinstance(items,list) or not 1<=len(items)<=300:raise ValueError('批次草稿数量或文档长度无效')
        identities=set();old_assets={a['id']:a for a in (existing or {}).get('assets',[])}
        for asset in assets:
            if not isinstance(asset,dict) or not isinstance(asset.get('id'),str) or not 1<=len(asset['id'])<=100 or asset['id'] in identities:raise ValueError('素材ID无效或重复')
            identities.add(asset['id']);safe_name(asset.get('name'))
        identities.update(old_assets)
        old_items={i['key']:i for i in (existing or {}).get('items',[])};keys=set();labels=set();prepared=[]
        for index,item in enumerate(items,1):
            key=str(uuid.UUID(item.get('key') or str(uuid.uuid4())))
            if key in keys:raise ValueError('任务ID重复')
            keys.add(key);old=old_items.get(key);label=old['label'] if old else item.get('label') or f'任务{index:02}'
            if not re.fullmatch(r'任务\d{2,}',label) or label in labels:raise ValueError('任务编号无效或重复')
            labels.add(label);prompt=item.get('prompt','');bindings=item.get('references',[])
            if not isinstance(prompt,str) or len(prompt)>16000 or not isinstance(bindings,list) or len(bindings)>9:raise ValueError('任务提示词或参考图数量无效')
            seen=set();slots=set();refs=[]
            for n,binding in enumerate(bindings,1):
                if not isinstance(binding,dict) or binding.get('assetId') not in identities or binding['assetId'] in seen:raise ValueError('任务引用未知或重复素材')
                slot=binding.get('slot',n)
                if type(slot) is not int or not 1<=slot<=9999 or slot in slots:raise ValueError('图片编号无效或重复')
                seen.add(binding['assetId']);slots.add(slot)
                asset=next((a for a in assets if a['id']==binding['assetId']),old_assets.get(binding['assetId']))
                ext=Path(asset['name']).suffix.lower()
                if ext not in {'.png','.jpg','.jpeg','.webp','.gif','.bmp','.avif'}:raise ValueError('参考图格式不支持')
                refs.append({'assetId':binding['assetId'],'slot':slot,'name':f'{label}-P{slot}{ext}','tag':f'<Picture {n}>','documentAlias':str(binding.get('documentAlias') or f'图{n}')[:300],'purpose':str(binding.get('purpose') or '参考图')[:2000]})
            optimized=item.get('optimized') or ''
            if optimized:optimized=checked_prompt(optimized,refs)
            fields={'prompt':prompt,'references':refs,'settings':settings}
            old_fields={key:old.get(key,existing.get('settings') if existing and key=='settings' else None) for key in fields} if old else {}
            if old:old_fields['references']=[{key:value for key,value in ref.items() if key not in {'path','sha256'}} for ref in old_fields['references']]
            changed=not old or any(fields[key]!=old_fields[key] for key in fields)
            row={**(copy.deepcopy(old) if old else {}),'key':key,'label':label,'prompt':prompt,'reason':str(item.get('reason',''))[:10000],'references':refs,'optimized':optimized,'settings':copy.deepcopy(settings),'revision':old.get('revision',0)+(1 if changed else 0) if old else 0,'versions':copy.deepcopy(old.get('versions',[])) if old else [],'next_version':old.get('next_version',1) if old else 1}
            if changed and old:row['optimized']=''
            prepared.append(row)
        # Keep historical tasks in the archive; UI has no task deletion of submitted history.
        if any(key not in keys and row.get('versions') for key,row in old_items.items()):raise ValueError('含历史版本的任务不能从批次中移除')
        return name,settings,assets,prepared,text

    def _uploads(self,batch,assets,uploads):
        old={a['id']:a for a in batch.get('assets',[])};new=[a for a in assets if a['id'] not in old]
        if len(new)!=len(uploads):raise ValueError('新增图片数量与上传清单不一致')
        stored=[];created=[];total=0;folder=self.folder(batch)
        try:
            for asset,upload in zip(new,uploads,strict=True):
                relative=f'图片/原始素材/{uuid.uuid4().hex}{Path(asset["name"]).suffix.lower()}';target=folder/relative;target.parent.mkdir(parents=True,exist_ok=True);created.append(target)
                total+=copy_limited(upload,target,20*1024*1024)
                if total>1024*1024*1024:raise ValueError('单次图片上传超过1GB')
                with Image.open(target) as image:
                    if image.format not in {'JPEG','PNG','WEBP','GIF','BMP','AVIF'}:raise ValueError('参考图格式不支持')
                    image.verify()
                stored.append({'id':asset['id'],'name':asset['name'],'path':relative,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()})
            return list(old.values())+stored,created
        except Exception:
            for path in created:path.unlink(missing_ok=True)
            raise

    def create(self,metadata,uploads,document=None):
        if metadata.get('schema')!=SCHEMA:return super().create(metadata,uploads,document)
        request_id=str(uuid.UUID(metadata.get('request_id','')));name,settings,assets,items,text=self._draft(metadata)
        signature=hashlib.sha256(json.dumps(metadata,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        with self.lock:
            try:
                existing=self.find(request_id)
                if existing['signature']!=signature:raise ValueError('同一提交标识的批次内容已改变')
                return existing
            except KeyError:pass
            identifier=str(uuid.uuid4());folder=name
            if (self.directory/folder).exists():folder=f'{name}-{time.strftime("%Y%m%d-%H%M%S")}-{identifier[:6]}'
            batch={'schema':SCHEMA,'id':identifier,'request_id':request_id,'signature':signature,'name':name,'folder':folder,'created_at':time.time(),'updated_at':time.time(),'status':'ready','revision':0,'mode':metadata.get('mode','manual'),'settings':settings,'document_text':text,'document_path':None,'assets':[],'items':items,'submissions':{},'next_sequence':1,'error':None}
            target=self.folder(batch);target.mkdir()
            try:
                for part in ('图片','视频','提示词','文档'):(target/part).mkdir()
                batch['assets'],_=self._uploads(batch,assets,uploads)
                if document:
                    filename=safe_name(document[0]);path=target/'文档/原始文件'/filename;path.parent.mkdir();copy_limited(document[1],path,32*1024*1024);batch['document_path']=path.relative_to(target).as_posix()
                (target/'文档/需求原文.txt').write_text(text,encoding='utf-8');self._save(batch)
            except Exception:
                if target.parent==self.directory.resolve() or target.parent.resolve()==self.directory.resolve():shutil.rmtree(target)
                raise
        if metadata.get('auto_start') is True:return self.enqueue(identifier,{'request_id':str(uuid.uuid5(uuid.UUID(request_id),'initial')),'task_keys':[i['key'] for i in items],'expected_revision':0})
        return self.get(identifier)

    def save_draft(self,identifier,metadata,uploads,document=None):
        signature=hashlib.sha256(json.dumps(metadata,ensure_ascii=False,sort_keys=True).encode()).hexdigest();request_id=str(uuid.UUID(metadata.get('draft_request_id','')))
        with self.lock:
            original=self._get(identifier)
            if original.get('schema')!=SCHEMA and original['status'] in {'running','paused','stopping'}:raise ValueError('旧批次仍在执行，请等待完成或停止后再保存编辑')
            batch=self._normalize(original)
            if batch.get('last_draft_request')==request_id:
                if batch.get('last_draft_signature')!=signature:raise ValueError('同一保存标识的草稿内容已改变')
                return self.get(identifier)
            if metadata.get('expected_revision')!=batch['revision']:raise ValueError('批次已在其他窗口更新，请重新载入后再保存')
            name,settings,assets,items,text=self._draft(metadata,batch);stored,created=self._uploads(batch,assets,uploads)
            try:
                batch.update(name=name,settings=settings,items=items,assets=stored,document_text=text,mode=metadata.get('mode',batch.get('mode','manual')),revision=batch['revision']+1,last_draft_request=request_id,last_draft_signature=signature)
                if document:
                    filename=safe_name(document[0]);path=self.folder(batch)/'文档/原始文件'/filename;path.parent.mkdir(exist_ok=True)
                    if path.exists() and batch.get('document_path')!=path.relative_to(self.folder(batch)).as_posix():raise ValueError('原始文档已存在，请更换文件名')
                    copy_limited(document[1],path,32*1024*1024);batch['document_path']=path.relative_to(self.folder(batch)).as_posix()
                (self.folder(batch)/'文档/需求原文.txt').write_text(text,encoding='utf-8');self._save(batch)
            except Exception:
                for path in created:path.unlink(missing_ok=True)
                raise
        return self.get(identifier)

    def enqueue(self,identifier,payload):
        request_id=str(uuid.UUID(payload.get('request_id','')));keys=payload.get('task_keys');signature=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
        with self.lock:
            original=self._get(identifier)
            if original.get('schema')!=SCHEMA and original['status'] in {'running','paused','stopping'}:raise ValueError('旧批次仍在执行，请等待完成或停止后再追加版本')
            batch=self._normalize(original);previous=batch['submissions'].get(request_id)
            if previous:
                if previous['signature']!=signature:raise ValueError('同一生成标识的任务内容已改变')
                return self.get(identifier)
            if payload.get('expected_revision')!=batch['revision']:raise ValueError('批次草稿已改变，请重新保存后再生成')
            if not isinstance(keys,list) or not keys or len(keys)!=len(set(keys)) or any(key not in {i['key'] for i in batch['items']} for key in keys):raise ValueError('要生成的任务清单无效')
            if sum(len(i['versions']) for i in batch['items'])+len(keys)>10000:raise ValueError('批次版本过多，请新建批次')
            selected=[next(i for i in batch['items'] if i['key']==key) for key in keys]
            for item in selected:
                if not item['prompt'].strip() or not item['references'] or batch['settings']['imageMode']=='first-frame' and len(item['references'])!=1:raise ValueError(f'{item["label"]}须填写提示词并添加有效参考图')
                names={ref['name'] for ref in item['references']}
                if any(name not in names for name in re.findall(r'@(任务\d+-P\d+\.[A-Za-z0-9]+)',item['prompt'])):raise ValueError(f'{item["label"]}引用了未添加的图片，请重新选择@引用')
            records=[]
            for item in selected:
                number=item['next_version'];item['next_version']+=1;refs=copy.deepcopy(item['references']);folder=self.folder(batch);assets={a['id']:a for a in batch['assets']}
                for ref in refs:
                    asset=assets[ref['assetId']];relative=f'图片/{item["label"]}/V{number}/{ref["name"]}';destination=folder/relative;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(folder/asset['path'],destination);ref.update(path=relative,sha256=asset['sha256'])
                snapshot={key:copy.deepcopy(item.get(key,'')) for key in ('prompt','optimized','reason','revision','label')};snapshot.update(references=refs,settings=copy.deepcopy(batch['settings']))
                key=str(uuid.uuid4());version={'key':key,'number':number,'sequence':batch['next_sequence'],'snapshot':snapshot,'status':'pending','job_id':None,'optimized':item.get('optimized',''),'error':None,'progress':0,'created_at':time.time(),'elapsed_seconds':None,'artifacts':{}}
                item['versions'].append(version);batch['next_sequence']+=1;records.append(key)
                directory=folder/'提示词'/item['label']/f'V{number}';directory.mkdir(parents=True,exist_ok=True);(directory/(video_stem(item['label'],refs)+'-原始提示词.txt')).write_text(item['prompt'],encoding='utf-8')
            batch['submissions'][request_id]={'signature':signature,'versions':records};batch.update(status='running',error=None);self._save(batch)
        self.schedule(identifier);return self.get(identifier)

    def _version_update(self,identifier,key,**changes):
        with self.lock:
            batch=self._get(identifier);version=next(v for i in batch['items'] for v in i['versions'] if v['key']==key)
            if 'progress' in changes:changes['progress']=max(version.get('progress',0),changes['progress'])
            version.update(changes);self._save(batch)

    def control(self,identifier,action):
        with self.lock:batch=self._get(identifier)
        if batch.get('schema')!=SCHEMA:return super().control(identifier,action)
        if action not in {'start','pause','resume','stop','retry'}:raise ValueError('批次操作无效')
        with self.lock:
            batch=self._get(identifier)
            if action in {'start','resume','retry'}:
                if action=='retry':
                    # Explicit retries get a new version, preserving the failed record.
                    keys=[i['key'] for i in batch['items'] if any(v['status'] in {'failed','canceled'} for v in i['versions'])]
                    if keys:return self.enqueue(identifier,{'request_id':str(uuid.uuid4()),'task_keys':keys,'expected_revision':batch['revision']})
                batch['status']='running'
            elif action=='pause':batch['status']='paused'
            else:batch['status']='stopping'
            self._save(batch)
        if action!='pause':self.schedule(identifier)
        return self.get(identifier)

    def _archive_version(self,batch,item,version,job):
        url=str(job.get('output',''))
        from urllib.parse import unquote
        url=unquote(url).replace('\\','/')
        if not url.startswith('/outputs/'):raise ValueError('生成结果路径无效')
        source=(self.output_dir/url[len('/outputs/'):]).resolve()
        if not source.is_relative_to(self.output_dir) or not source.is_file():raise ValueError('生成视频不存在或不属于输出目录')
        snapshot=version['snapshot'];stem=video_stem(item['label'],snapshot['references']);relative=f'视频/{item["label"]}/V{version["number"]}/{stem}{source.suffix.lower()}';target=self.folder(batch)/relative;target.parent.mkdir(parents=True,exist_ok=True)
        temporary=target.with_name(target.name+'.new');shutil.copy2(source,temporary);temporary.replace(target)
        actual={key:job.get(key) for key in ('resolution','duration','steps','seed','reference_model','acceleration_mode')};elapsed=job.get('elapsed_seconds')
        if elapsed is None:elapsed=max(0,(job.get('completed_at') or time.time())-(job.get('started_at') or version.get('submitted_at') or time.time()))
        directory=self.folder(batch)/'提示词'/item['label']/f'V{version["number"]}';directory.mkdir(parents=True,exist_ok=True)
        (directory/(stem+'-生成参数.json')).write_text(json.dumps({'task':item['label'],'version':version['number'],'settings':actual,'references':snapshot['references'],'prompt':snapshot['prompt'],'optimized':version['optimized'],'elapsed_seconds':elapsed},ensure_ascii=False,indent=2),encoding='utf-8')
        self._version_update(batch['id'],version['key'],status='completed',error=None,progress=100,completed_at=time.time(),elapsed_seconds=elapsed,actual_settings=actual,artifacts={'video':relative,'source_output':job['output'],'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'bytes':target.stat().st_size})

    def _write_summary(self,batch):
        rows=[];text=[f'# {batch["name"]}', '']
        for item in batch['items']:
            for version in item.get('versions',[]):
                snapshot=version['snapshot'];entry={'任务':item['label'],'版本':version['number'],'状态':version['status'],'参考图':snapshot['references'],'视频':version.get('artifacts',{}),'实际参数':version.get('actual_settings',snapshot['settings']),'生成耗时秒':version.get('elapsed_seconds'),'原始提示词':snapshot['prompt'],'优化提示词':version.get('optimized','')};rows.append(entry)
                text.extend([f'## {item["label"]} · V{version["number"]}', '', '参考图：'+ '、'.join(r['name'] for r in snapshot['references']), '视频：'+version.get('artifacts',{}).get('video','尚未完成'), '', '原始提示词：', snapshot['prompt'], '', '优化提示词：', version.get('optimized','尚未优化'), '', '生成参数：', '```json', json.dumps(entry['实际参数'],ensure_ascii=False,indent=2), '```', ''])
        directory=self.folder(batch)/'文档';temporary=directory/'提示词文档.md.new';temporary.write_text('\n'.join(text),encoding='utf-8');temporary.replace(directory/'提示词文档.md');atomic_json(directory/'生成参数与引用清单.json',rows)

    def export(self,identifier):
        with self.lock:
            batch=self._get(identifier)
            if batch.get('schema')==SCHEMA:self._write_summary(batch)
        return super().export(identifier)

    def _run(self,identifier):
        with self.lock:batch=self._get(identifier)
        if batch.get('schema')!=SCHEMA:return super()._run(identifier)
        try:
            while not self.closing.is_set():
                with self.lock:batch=self._get(identifier)
                entries=sorted([(i,v) for i in batch['items'] for v in i['versions'] if v['status'] not in ITEM_FINAL],key=lambda pair:pair[1]['sequence'])
                active=next(((i,v) for i,v in entries if v.get('job_id')),None)
                if active:
                    item,version=active;job=self.jobs.get(version['job_id'])
                    if not job:
                        if version['status']=='submitting' and batch['status']=='running':
                            effective={**batch,'settings':version['snapshot']['settings']};payload,_=self._payload(effective,{**version['snapshot'],'key':item['key']});payload['prompt']=version['optimized'];self.ensure_backend();job=self.jobs.create(payload,request_id=version['job_id'])
                        else:self._version_update(identifier,version['key'],status='failed',error='生成记录丢失，请核对后重试');continue
                    job=record(job)
                    if batch['status']=='stopping' and job['status'] not in FINAL:job=record(self.jobs.cancel(version['job_id']))
                    if job['status']=='done':self._archive_version(batch,item,version,job)
                    elif job['status'] in {'error','canceled'}:self._version_update(identifier,version['key'],status='canceled' if job['status']=='canceled' else 'failed',error=str(job.get('error') or job.get('message') or '生成失败')[:3000],completed_at=time.time())
                    else:
                        progress=min(99,max(version.get('progress',0),job.get('progress') or 0))
                        if progress!=version.get('progress'):self._version_update(identifier,version['key'],progress=progress)
                        self.closing.wait(self.poll_seconds)
                    continue
                if batch['status']=='stopping':
                    for _,version in entries:self._version_update(identifier,version['key'],status='canceled',error='用户停止队列')
                    self._update(identifier,status='stopped');return
                if not entries:
                    versions=[v for i in batch['items'] for v in i['versions']];self._write_summary(batch);self._update(identifier,status='partial_failed' if any(v['status']=='failed' for v in versions) else 'completed' if versions else 'ready');return
                if batch['status']!='running':return
                item,version=entries[0]
                try:
                    self._version_update(identifier,version['key'],status='optimizing',error=None)
                    snapshot=version['snapshot'];effective={**batch,'settings':snapshot['settings']};payload,request=self._payload(effective,{**snapshot,'key':item['key']})
                    # Resolve aliases from the frozen per-version reference list.
                    for entry,ref,image in zip(request['manifest'],snapshot['references'],request['images'],strict=True):entry['name']=ref['name'];image['name']=ref['name']
                    prompt=version.get('optimized')
                    if not prompt:
                        optimized=self.optimize(request)
                        if optimized.get('optimizer',{}).get('source')!='assistant':raise RuntimeError(optimized.get('optimizer',{}).get('warning') or 'AI助手未完成优化，请检查配置')
                        prompt=optimized.get('prompt')
                    prompt=checked_prompt(prompt,snapshot['references']);directory=self.folder(batch)/'提示词'/item['label']/f'V{version["number"]}';directory.mkdir(parents=True,exist_ok=True);(directory/(video_stem(item['label'],snapshot['references'])+'-优化提示词.txt')).write_text(prompt,encoding='utf-8')
                    self._version_update(identifier,version['key'],optimized=prompt,status='prepared')
                    with self.lock:current=self._get(identifier)
                    if current['status']!='running':continue
                    self.ensure_backend();job_id=str(uuid.uuid5(uuid.UUID(identifier),version['key']));payload['prompt']=prompt
                    with self.lock:
                        current=self._get(identifier)
                        if current['status']!='running':continue
                        self._version_update(identifier,version['key'],job_id=job_id,status='submitting',submitted_at=time.time())
                        self.jobs.create(payload,request_id=job_id);self._version_update(identifier,version['key'],status='generating')
                except Exception as error:self._version_update(identifier,version['key'],status='failed',error=str(error)[:3000],completed_at=time.time())
        except Exception as error:self._update(identifier,status='partial_failed',error=str(error)[:3000])
