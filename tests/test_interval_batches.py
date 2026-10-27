import copy
import json
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.clone_center import CloneManager, install_routes, probe
from app.interval_batches import IntervalBatchService, execution_plan


def segment(start,end,id='a'):
    return {'id':id,'name':id.upper(),'start':start,'end':end,'instruction':'保持源片动作，按本段要求创作。','compiled_instruction':'保持 <Video 1> 的动作，按本段要求创作。','refs':[],'target':'前景物体','preserve':['动作','镜头']}


def test_limit_windows_and_crossing_intervals():
    plan=execution_plan([segment(0,20),segment(25,55,'b')],55)
    assert [(w['start'],w['end']) for w in plan['windows']]==[(0,15),(15,30),(30,45),(45,55)]
    assert [(j['start'],j['end']) for j in plan['jobs']]==[(0,15),(15,20),(25,30),(30,45),(45,55)]
    assert [j['generation_duration'] for j in plan['jobs']]==[15,5,5,15,10]
    assert len(execution_plan([segment(0,60)],60)['windows'])==4


def test_short_crossings_and_fractional_tail_never_exceed_limit():
    plan=execution_plan([segment(44,46)],46)
    assert [j['generation_duration'] for j in plan['jobs']]==[2,2]
    assert plan['jobs'][-1]['pad_frames']==24
    assert [j['trim_frames'] for j in plan['jobs']]==[24,24]
    fractional=execution_plan([segment(0,55.03)],55.03)
    assert fractional['total_frames']==1320
    assert all(0<j['generation_duration']<=15 for j in fractional['jobs'])
    with pytest.raises(ValueError,match='重叠'):
        execution_plan([segment(0,10),segment(9,20,'b')],60)
    with pytest.raises(ValueError):
        execution_plan([segment(0,float('nan'))],60)


@pytest.fixture
def runtime(tmp_path,monkeypatch):
    manager=CloneManager(object(),lambda value:value,root=tmp_path/'clone')
    output=tmp_path/'output';output.mkdir()
    calls=[]
    def fake_submit(kind,payload):
        assert kind=='generate-prepared'
        assert payload['start']==0 and 2<=payload['end']<=15
        asset=manager.asset(payload['source_id'],'video')
        assert asset['duration']<=15.001
        task_id=uuid4().hex;filename=f'{task_id}.mp4'
        shutil.copyfile(manager.folder(asset['id'])/asset['file'],output/filename)
        row={'id':task_id,'kind':'generate','status':'done','percent':100,'created_at':time.time(),'updated_at':time.time(),'request':copy.deepcopy(payload),'message':'受控测试输出，非AI成片','result':{'video':f'/outputs/{filename}'}}
        manager.store.save(row);manager.tasks[task_id]=row;calls.append(row)
        return copy.deepcopy(row)
    monkeypatch.setattr(manager,'submit',fake_submit)
    api=FastAPI();install_routes(api,manager.jobs,lambda value:value,manager=manager,interval_output_dir=output)
    def source(duration):
        aid=uuid4().hex;folder=manager.folder(aid);folder.mkdir();path=folder/'source.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i',f'testsrc2=size=96x64:rate=24:duration={duration}',
                        '-f','lavfi','-i',f'sine=frequency=440:sample_rate=24000:duration={duration}',
                        '-c:v','libx264','-preset','ultrafast','-c:a','aac','-shortest',str(path)],check=True,capture_output=True)
        info=probe(path)
        (folder/'asset.json').write_text(json.dumps({'id':aid,'kind':'video','file':path.name,'name':'long-source.mp4',**info}),encoding='utf-8')
        return aid
    yield manager,TestClient(api),source,output,calls
    manager.interval_batches.executor.shutdown(wait=True)
    manager.executor.shutdown(wait=True)


def wait(client,batch_id):
    deadline=time.monotonic()+40
    while time.monotonic()<deadline:
        row=client.get(f'/api/clone/interval-batches/{batch_id}').json()
        if row['status'] in ('done','error','canceled'):
            assert row['status']=='done',row.get('message')
            return row
        time.sleep(.05)
    pytest.fail('批次处理超时')


def payload(source,segments,prepare_only=False):
    return {'request_id':'interval-'+uuid4().hex,'source_id':source,'segments':segments,'image_assets':[],
            'settings':{'resolution':'0.2MP 16:9 - 608x352','steps':12,'seed':'','upscale':False},'output':'full','prepare_only':prepare_only}


def test_real_cuts_bounded_submissions_idempotency_and_full_composition(runtime):
    manager,client,source,output,calls=runtime
    request=payload(source(55),[segment(0,20),segment(25,55,'b')])
    first=client.post('/api/clone/interval-batches',json=request)
    assert first.status_code==200,first.text
    same=client.post('/api/clone/interval-batches',json=request).json()
    assert same['id']==first.json()['id']
    batch=wait(client,first.json()['id'])
    assert len(calls)==5
    assert [row['request']['end'] for row in calls]==[15,5,5,15,10]
    assert all(row['request']['source_id']!=request['source_id'] for row in calls)
    result=output/Path(batch['result']['video']).name
    assert abs(probe(result)['duration']-55)<.08
    assert IntervalBatchService.has_audio(result)
    assert batch['result']['duration']==55


def test_one_second_tail_is_padded_for_h3_then_trimmed_back(runtime):
    manager,client,source,output,calls=runtime
    response=client.post('/api/clone/interval-batches',json=payload(source(46),[segment(44,46)]))
    batch=wait(client,response.json()['id'])
    assert len(calls)==2 and all(row['request']['end']==2 for row in calls)
    assert batch['children'][-1]['job']['pad_frames']==24
    assert abs(probe(output/Path(batch['result']['video']).name)['duration']-46)<.08


def test_prepare_only_cuts_without_generation_and_rejects_bad_batch(runtime):
    manager,client,source,output,calls=runtime
    request=payload(source(55),[segment(0,55)],prepare_only=True)
    response=client.post('/api/clone/interval-batches',json=request)
    batch=wait(client,response.json()['id'])
    assert len(batch['children'])==4 and calls==[]
    assert batch['result']['prepare_only'] is True
    assert [child['payload']['end'] for child in batch['children']]==[15,15,15,10]
    for child in batch['children']:
        asset=manager.asset(child['source_id'])
        assert probe(manager.folder(asset['id'])/asset['file'])['duration']<=15.001
    request['segments']=[segment(0,20),segment(19,30,'b')]
    request['request_id']='bad-'+uuid4().hex
    assert client.post('/api/clone/interval-batches',json=request).status_code==400


def test_child_request_remaps_only_selected_picture_and_rejects_other_media():
    request={'settings':{},'image_assets':[{'key':'first','asset_id':'1'},{'key':'second','asset_id':'2'}]}
    row=segment(0,15);row.update(refs=['second'],compiled_instruction='将 <Video 1> 中的人物换成 <Picture 2>。')
    job=execution_plan([row],55)['jobs'][0]
    child=IntervalBatchService.child_request(request,row,job,'clip')
    assert child['reference_images']==['2']
    assert '<Picture 1>' in child['prompt'] and '<Picture 2>' not in child['prompt']
    row['compiled_instruction']='参考 <Video 2>'
    with pytest.raises(ValueError,match='一个主源视频'):
        IntervalBatchService.child_request(request,row,job,'clip')


def test_selected_output_keeps_only_chosen_times_and_corresponding_audio(runtime):
    manager,client,source,output,calls=runtime
    request=payload(source(55),[segment(1,3),segment(17,20,'b')]);request['output']='selected'
    batch=wait(client,client.post('/api/clone/interval-batches',json=request).json()['id'])
    result=output/Path(batch['result']['video']).name
    assert batch['result']['duration']==5
    assert abs(probe(result)['duration']-5)<.08
    assert IntervalBatchService.has_audio(result)


def test_retry_keeps_successful_children_and_only_resubmits_failed_piece(runtime,monkeypatch):
    manager,client,source,output,calls=runtime
    original_submit=manager.submit;injected=[False]
    def fail_one(kind,request):
        row=original_submit(kind,request)
        if request['interval_job_index']==1 and not injected[0]:
            injected[0]=True;manager.update(row['id'],status='error',message='受控失败')
            return manager.get(row['id'])
        return row
    monkeypatch.setattr(manager,'submit',fail_one)
    request=payload(source(55),[segment(0,31)])
    batch_id=client.post('/api/clone/interval-batches',json=request).json()['id']
    deadline=time.monotonic()+40
    while time.monotonic()<deadline:
        row=client.get(f'/api/clone/interval-batches/{batch_id}').json()
        if row['status']=='error' and batch_id not in manager.interval_batches.running:
            break
        time.sleep(.03)
    assert row['status']=='error'
    assert len(calls)==3
    successful={child['index']:child['task_id'] for child in row['children'] if child['index']!=1}
    response=client.post(f'/api/clone/interval-batches/{batch_id}/retry')
    assert response.status_code==200,response.text
    result=wait(client,batch_id)
    assert len(calls)==4
    assert all(child['task_id']==successful[child['index']] for child in result['children'] if child['index'] in successful)


def test_high_bit_depth_odd_source_is_normalized_for_h3_and_playback(runtime):
    manager,client,_source,output,_calls=runtime
    aid=uuid4().hex;folder=manager.folder(aid);folder.mkdir();path=folder/'source.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc=size=95x63:rate=24:duration=4',
                    '-vf','format=yuv444p10le','-c:v','ffv1','-f','matroska',str(path)],check=True,capture_output=True)
    (folder/'asset.json').write_text(json.dumps({'id':aid,'kind':'video','file':path.name,'name':'10bit.mkv',**probe(path)}),encoding='utf-8')
    row=wait(client,client.post('/api/clone/interval-batches',json=payload(aid,[segment(0,4)])).json()['id'])
    final=output/Path(row['result']['video']).name
    report=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height,pix_fmt','-of','json',str(final)],check=True,capture_output=True,text=True)
    stream=json.loads(report.stdout)['streams'][0]
    assert (stream['width'],stream['height'],stream['pix_fmt'])==(96,64,'yuv420p')
