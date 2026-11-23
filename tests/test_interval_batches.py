import copy
import json
import shutil
import subprocess
import time
from types import SimpleNamespace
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
    assert [(j['start'],j['end']) for j in plan['jobs']]==[(0,15),(15,30),(30,45),(45,55)]
    assert [j['generation_duration'] for j in plan['jobs']]==[15,15,15,10]
    assert [(e['start'],e['end']) for e in plan['jobs'][1]['edits']]==[(15,20),(25,30)]
    assert len(execution_plan([segment(0,60)],60)['windows'])==4


def test_short_crossings_and_fractional_tail_never_exceed_limit():
    plan=execution_plan([segment(44,46)],46)
    assert [j['generation_duration'] for j in plan['jobs']]==[2,2]
    assert plan['jobs'][-1]['pad_frames']==24
    assert [e['trim_frames'] for j in plan['jobs'] for e in j['edits']]==[24,24]
    fractional=execution_plan([segment(0,55.03)],55.03)
    assert fractional['total_frames']==1320
    assert all(0<j['generation_duration']<=15 for j in fractional['jobs'])
    with pytest.raises(ValueError,match='重叠'):
        execution_plan([segment(0,10),segment(9,20,'b')],60)
    with pytest.raises(ValueError):
        execution_plan([segment(0,float('nan'))],60)


def test_source_pts_are_kept_separate_from_h3_frame_alignment():
    request=segment(.4,.84)
    edit=execution_plan([request],2)['jobs'][0]['edits'][0]
    assert request['start']==.4 and edit['source_start']==.4 and edit['source_end']==.84
    assert edit['start']==10/24 and edit['end']==20/24
    assert abs(edit['alignment_start_ms']-16.6666666667)<1e-6


def test_only_modified_intervals_enter_backend_generation_windows():
    rows=[segment(0,2),{**segment(15,30,'b'),'instruction':' '},
          {**segment(30,40,'c'),'edit_enabled':False,'refs':['removed']}]
    plan=execution_plan(rows,40)
    assert [job['window_index'] for job in plan['jobs']]==[0]
    assert [span['segment_id'] for span in plan['jobs'][0]['edits']]==['a']
    with pytest.raises(ValueError,match='本段要求'):
        execution_plan(rows[1:],40)


@pytest.fixture
def runtime(tmp_path,monkeypatch):
    manager=CloneManager(SimpleNamespace(_comfy=None),lambda value:value,root=tmp_path/'clone')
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
    assert len(calls)==4
    assert [row['request']['end'] for row in calls]==[15,15,15,10]
    assert all(row['request']['source_id']!=request['source_id'] for row in calls)
    result=output/Path(batch['result']['video']).name
    assert abs(probe(result)['duration']-55)<.08
    assert IntervalBatchService.has_audio(result)
    assert batch['result']['duration']==55


def test_one_second_tail_is_padded_for_h3_then_trimmed_back(runtime):
    manager,client,source,output,calls=runtime
    response=client.post('/api/clone/interval-batches',json=payload(source(46),[segment(44,46)]))
    batch=wait(client,response.json()['id'])
    assert [row['request']['end'] for row in calls]==[2,2]
    assert batch['children'][-1]['job']['pad_frames']==24
    assert abs(probe(output/Path(batch['result']['video']).name)['duration']-46)<.08


def test_short_edit_padding_repeats_last_edited_frame_not_following_scene(runtime):
    manager,client,source,output,calls=runtime
    source_id=source(3);original=manager.folder(source_id)/manager.asset(source_id)['file']
    subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=blue:size=96x64:rate=24:duration=3',
                    '-vf',"drawbox=color=red:t=fill:enable='gte(t,1)'",'-c:v','libx264',str(original)],check=True,capture_output=True)
    request=payload(source_id,[segment(.5,1)],prepare_only=True)
    batch=wait(client,client.post('/api/clone/interval-batches',json=request).json()['id'])
    job=batch['plan']['jobs'][0];assert job['clip_start']==.5 and job['clip_end']==1 and job['pad_frames']==36
    asset=manager.asset(batch['children'][0]['source_id']);clip=manager.folder(asset['id'])/asset['file']
    frame=subprocess.run(['ffmpeg','-v','error','-ss','1.5','-i',str(clip),'-frames:v','1','-vf','scale=1:1','-pix_fmt','rgb24','-f','rawvideo','-'],check=True,capture_output=True).stdout
    assert frame[2]>220 and max(frame[:2])<30
    assert calls==[]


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
    capability=client.get('/api/clone/interval-batches/capabilities').json()
    assert capability['multiple_edits_per_request'] is True
    assert capability['execution_schema']==batch['plan']['schema']
    request['execution_schema']='studio.interval-execution/future'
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


def test_window_prompt_keeps_local_times_and_independent_picture_bindings():
    request={'settings':{},'image_assets':[{'key':'unused','asset_id':'0'},{'key':'person','asset_id':'1'},{'key':'outfit','asset_id':'2'}]}
    a=segment(16,18);a.update(refs=['person'],compiled_instruction='人物参考 <Picture 2>。')
    b=segment(19,21,'b');b.update(refs=['outfit'],compiled_instruction='服装参考 <Picture 3>。')
    job=execution_plan([b,a],45)['jobs'][0]
    assert job['window_index']==1 and len(job['edits'])==2
    child=IntervalBatchService.child_request(request,[b,a],job,'clip')
    assert child['reference_images']==['1','2']
    assert child['end']==5
    assert '0.000000–2.000000 秒' in child['prompt']
    assert '3.000000–5.000000 秒' in child['prompt']
    assert '人物参考 <Picture 1>' in child['prompt']
    assert '服装参考 <Picture 2>' in child['prompt']
    # 即使另一段已经上传此图，本段也不能越过自己的绑定引用它。
    a['compiled_instruction']='人物参考 <Picture 3>。'
    with pytest.raises(ValueError,match='本段绑定'):
        IntervalBatchService.child_request(request,[a,b],job,'clip')


def test_invalid_later_window_is_rejected_before_any_cuts_or_generation(runtime,monkeypatch):
    manager,client,source,output,calls=runtime
    request=payload(source(30),[segment(1,3),segment(17,19,'b')])
    request['segments'][1]['compiled_instruction']='x'*7001
    def unexpected_cut(*_args):
        pytest.fail('整批校验失败时不应裁切或提交前面的窗口')
    monkeypatch.setattr(manager.interval_batches,'cut',unexpected_cut)
    response=client.post('/api/clone/interval-batches',json=request)
    assert response.status_code==400 and '7000' in response.json()['detail']
    assert calls==[]


@pytest.mark.parametrize('selected',[False,True])
def test_multiple_edits_share_one_real_request_and_preserve_gaps(runtime,monkeypatch,selected):
    manager,client,source,output,calls=runtime
    original_submit=manager.submit
    def generated_window(kind,request):
        row=original_submit(kind,request)
        # 整个窗口背景白色，1–3 秒红色、4–6 秒蓝色，检验回拼的局部时间与空白保留。
        path=output/Path(row['result']['video']).name
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=white:size=96x64:rate=24:duration=5',
                        '-vf',"drawbox=color=red:t=fill:enable='gte(t,0)*lt(t,2)',drawbox=color=blue:t=fill:enable='gte(t,3)*lt(t,5)'",
                        '-c:v','libx264','-pix_fmt','yuv420p',str(path)],check=True,capture_output=True)
        return row
    monkeypatch.setattr(manager,'submit',generated_window)
    source_id=source(30)
    request=payload(source_id,[segment(1,3),segment(4,6,'b')]);request['output']='selected' if selected else 'full'
    batch=wait(client,client.post('/api/clone/interval-batches',json=request).json()['id'])
    assert len(calls)==1 and calls[0]['request']['end']==5
    assert len(batch['plan']['jobs'][0]['edits'])==2
    result=output/Path(batch['result']['video']).name
    assert batch['result']['duration']==(4 if selected else 30)
    assert abs(probe(result)['duration']-batch['result']['duration'])<.08
    assert IntervalBatchService.has_audio(result)
    def pixel(path,at):
        frame=subprocess.run(['ffmpeg','-nostdin','-v','error','-ss',str(at),'-i',str(path),'-frames:v','1','-vf','scale=1:1','-pix_fmt','rgb24','-f','rawvideo','-'],check=True,capture_output=True)
        return tuple(frame.stdout)
    red=pixel(result,1 if selected else 2);blue=pixel(result,3 if selected else 5)
    assert red[0]>220 and max(red[1:])<30
    assert blue[2]>220 and max(blue[:2])<30
    if not selected:
        original=manager.folder(source_id)/manager.asset(source_id)['file']
        for at in (.5,3.5,7,17):
            assert max(abs(a-b) for a,b in zip(pixel(result,at),pixel(original,at)))<12


def test_saved_v1_batch_still_runs_without_regrouping(runtime):
    manager,client,source,output,calls=runtime
    request=payload(source(20),[segment(1,3),segment(4,6,'b')])
    jobs=[]
    for row in request['segments']:
        start,end=row['start'],row['end']
        jobs.append({'segment_id':row['id'],'segment_name':row['name'],'window_index':0,
                     'start_frame':start*24,'end_frame':end*24,'start':start,'end':end,
                     'clip_start_frame':start*24,'clip_end_frame':end*24,'clip_start':start,'clip_end':end,
                     'generation_frames':48,'generation_duration':2,'pad_frames':0,'trim_start_frame':0,'trim_frames':48})
    batch_id=uuid4().hex;manager.folder(batch_id).mkdir()
    batch={'id':batch_id,'kind':'interval-batch','status':'queued','created_at':time.time(),'updated_at':time.time(),
           'request':request,'plan':{'fps':24,'total_frames':480,'duration':20,'jobs':jobs},'children':[]}
    manager.store.save(batch);manager.tasks[batch_id]=batch
    manager.interval_batches.run(batch_id)
    result=wait(client,batch_id)
    assert len(calls)==2 and [call['request']['end'] for call in calls]==[2,2]
    assert '0.000000–2.000000 秒' in calls[0]['request']['prompt']
    assert abs(probe(output/Path(result['result']['video']).name)['duration']-20)<.08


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
