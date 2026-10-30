import copy
import io
import json
import threading
import time
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.batch_tasks import BatchTasks,install_routes


class FakeJobs:
    def __init__(self,output,auto=True):self.output=output;output.mkdir(parents=True);self.rows={};self.calls=[];self.auto=auto;self.lock=threading.Lock()
    def create(self,payload,*,request_id):
        with self.lock:
            if request_id in self.rows:return self.rows[request_id]
            self.calls.append(copy.deepcopy(payload));row={'id':request_id,'status':'running','progress':20,'message':'生成中',**payload};self.rows[request_id]=row
            if self.auto:self.finish(request_id)
            return row
    def finish(self,identifier):
        path=self.output/(identifier+'.mp4');path.write_bytes(b'unit-test-video')
        self.rows[identifier].update(status='done',progress=100,output='/outputs/'+path.name)
    def get(self,identifier):return self.rows.get(identifier)
    def cancel(self,identifier):self.rows[identifier]['status']='canceled';return self.rows[identifier]


def inputs(items=2):
    texts=[f'需求{i+1}：图1为背景、图2为人物，固定机位。' for i in range(items)]
    metadata={'request_id':str(uuid.uuid4()),'name':'测试批次','document_text':'\n'.join(texts),'settings':{'resolution':'0.2MP 16:9 - 608x352','duration':1,'steps':4,'imageMode':'reference'},'assets':[{'id':'person','name':'同名.png'},{'id':'scene','name':'同名.png'}],
      'items':[{'label':str(i+1),'prompt':text,'references':[{'assetId':'scene','documentAlias':'图1','purpose':'背景'},{'assetId':'person','documentAlias':'图2','purpose':'人物'}]} for i,text in enumerate(texts)]}
    files=[]
    for color in ('red','blue'):
        stream=io.BytesIO();Image.new('RGB',(32,32),color).save(stream,format='PNG');stream.seek(0);files.append(stream)
    return metadata,files


def optimize(request):return {'prompt':'背景 <Picture 1>；人物 <Picture 2>；固定机位。','optimizer':{'source':'assistant'}}


def wait(manager,identifier,status,timeout=5):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        batch=manager.get(identifier)
        if batch['status']==status:return batch
        time.sleep(.01)
    raise AssertionError(manager.get(identifier))


def test_serial_generation_archives_originals_and_idempotent_submission(tmp_path):
    jobs=FakeJobs(tmp_path/'generated');calls=[]
    def assistant(request):calls.append(request);return optimize(request)
    manager=BatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=assistant,poll_seconds=.01)
    try:
        metadata,files=inputs();batch=manager.create(metadata,files,('需求原文.txt',io.BytesIO(b'original-document')))
        duplicate=manager.create(metadata,files)
        assert duplicate['id']==batch['id']
        manager.control(batch['id'],'start');done=wait(manager,batch['id'],'completed')
        assert len(jobs.calls)==2 and len(calls)==2
        assert [entry['id'] for entry in calls[0]['manifest']]==['scene','person']
        assert jobs.calls[0]['reference_images'][0]!=jobs.calls[0]['reference_images'][1]
        with Image.open(tmp_path/'input'/jobs.calls[0]['reference_images'][0]) as image:assert image.getpixel((0,0))==(0,0,255)
        folder=Path(done['directory']);assert len(list((folder/'图片').iterdir()))==2
        assert (folder/'文档/原始文件/需求原文.txt').read_bytes()==b'original-document'
        assert (folder/'文档/需求原文.txt').read_text(encoding='utf-8')==metadata['document_text']
        assert (folder/'视频/1.mp4').read_bytes()==b'unit-test-video'
        assert '<Picture 2>' in (folder/'提示词/2-优化提示词.txt').read_text(encoding='utf-8')
        assert json.loads((folder/'批次信息.json').read_text(encoding='utf-8'))['status']=='completed'
        manager.control(batch['id'],'start');assert len(jobs.calls)==2
        assert manager.control(batch['id'],'stop')['status']=='completed'
        with zipfile.ZipFile(manager.export(batch['id'])) as archive:assert '测试批次/视频/2.mp4' in archive.namelist()
        with pytest.raises(ValueError):manager.file(batch['id'],'../../batch-tasks.sqlite3')
    finally:manager.close()


def test_pause_and_resume_do_not_submit_next_item_or_duplicate_completed_job(tmp_path):
    jobs=FakeJobs(tmp_path/'generated',auto=False);manager=BatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=optimize,poll_seconds=.01)
    try:
        metadata,files=inputs();batch=manager.create(metadata,files);manager.control(batch['id'],'start')
        end=time.monotonic()+3
        while not jobs.rows and time.monotonic()<end:time.sleep(.01)
        manager.control(batch['id'],'pause');jobs.finish(next(iter(jobs.rows)))
        end=time.monotonic()+3
        while manager.get(batch['id'])['completed']!=1 and time.monotonic()<end:time.sleep(.01)
        assert len(jobs.calls)==1 and manager.get(batch['id'])['status']=='paused'
        manager.control(batch['id'],'resume')
        end=time.monotonic()+3
        while len(jobs.calls)<2 and time.monotonic()<end:time.sleep(.01)
        jobs.finish(list(jobs.rows)[-1]);wait(manager,batch['id'],'completed');assert len(jobs.calls)==2
    finally:manager.close()


def test_restart_recovers_a_reserved_submission_id_without_duplicate_generation(tmp_path):
    jobs=FakeJobs(tmp_path/'generated');manager=BatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=optimize,poll_seconds=.01)
    metadata,files=inputs(1);batch=manager.create(metadata,files)
    with manager.lock:
        saved=manager._get(batch['id']);item=saved['items'][0];identifier=str(uuid.uuid5(uuid.UUID(batch['id']),item['key']+':0'));item.update(job_id=identifier,status='submitting',optimized=optimize({})['prompt']);saved['status']='running';manager._save(saved)
    manager.close()
    recovered=BatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=optimize,poll_seconds=.01)
    try:
        done=wait(recovered,batch['id'],'completed');assert done['items'][0]['job_id']==identifier;assert len(jobs.calls)==1
    finally:recovered.close()


def test_failed_optimization_never_submits_video_and_requires_explicit_retry(tmp_path):
    jobs=FakeJobs(tmp_path/'generated');manager=BatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=lambda request:{'prompt':request['prompt'],'optimizer':{'source':'passthrough'}},poll_seconds=.01)
    try:
        metadata,files=inputs(1);batch=manager.create(metadata,files);manager.control(batch['id'],'start');wait(manager,batch['id'],'partial_failed');assert not jobs.calls
        manager.optimize=optimize;manager.control(batch['id'],'retry');wait(manager,batch['id'],'completed');assert len(jobs.calls)==1
    finally:manager.close()


def test_upload_api_persists_and_downloads_real_files(tmp_path):
    jobs=FakeJobs(tmp_path/'generated');app=FastAPI();manager=install_routes(app,jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=optimize)
    with TestClient(app) as client:
        metadata,files=inputs(1);metadata['auto_start']=True
        uploads=[('images',('ignored-upload-name.png',file.getvalue(),'image/png')) for file in files]
        response=client.post('/api/batch-tasks',data={'metadata':json.dumps(metadata)},files=uploads)
        assert response.status_code==200,response.text
        batch=response.json();done=wait(manager,batch['id'],'completed')
        assert client.get('/api/batch-tasks/by-request/'+metadata['request_id']).json()['id']==batch['id']
        assert client.get('/api/batch-tasks/'+batch['id']+'/file',params={'path':'视频/1.mp4'}).content==b'unit-test-video'
        assert client.get('/api/batch-tasks/'+batch['id']+'/file',params={'path':'../batch-tasks.sqlite3'}).status_code==400
        zipped=client.get('/api/batch-tasks/'+batch['id']+'/archive.zip');assert zipped.status_code==200
        with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive:assert '测试批次/视频/1.mp4' in archive.namelist()


def test_unknown_bindings_and_unmatched_images_rejected_without_partial_directory(tmp_path):
    jobs=FakeJobs(tmp_path/'generated');manager=BatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=optimize)
    try:
        metadata,files=inputs(1);metadata['items'][0]['references'][0]['assetId']='not-uploaded'
        with pytest.raises(ValueError):manager.create(metadata,files)
        assert not list(manager.directory.glob('测试批次*'))
    finally:manager.close()
