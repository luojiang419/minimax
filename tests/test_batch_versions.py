import copy
import io
import json
import time
import uuid
import zipfile
from pathlib import Path

import pytest
from app.batch_versions import VersionedBatchTasks,video_stem
from tests.test_batch_tasks_backend import FakeJobs,inputs,optimize,wait


def draft():
    metadata,files=inputs();metadata.update(schema='studio.batch-tasks/v2',mode='manual',auto_start=False)
    metadata['items']=[{**item,'key':str(uuid.uuid4()),'label':f'任务{i:02}'} for i,item in enumerate(metadata['items'],1)]
    return metadata,files


def manager(tmp_path,auto=True):
    jobs=FakeJobs(tmp_path/'generated',auto=auto)
    return VersionedBatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=optimize,poll_seconds=.01),jobs


def enqueue(service,batch,keys,request_id=None):
    return service.enqueue(batch['id'],{'request_id':request_id or str(uuid.uuid4()),'task_keys':keys,'expected_revision':batch['revision']})


def until(predicate,timeout=4):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.01)
    raise AssertionError('condition timed out')


def test_fifo_versions_freeze_draft_and_retry_request_is_idempotent(tmp_path):
    service,jobs=manager(tmp_path,False)
    try:
        data,files=draft();batch=service.create(data,files);key=batch['items'][0]['key'];request=str(uuid.uuid4())
        enqueue(service,batch,[key],request);enqueue(service,batch,[key],request)
        until(lambda:len(jobs.calls)==1)
        modified=copy.deepcopy(data);modified.update(expected_revision=0,draft_request_id=str(uuid.uuid4()));modified['items'][0]['prompt']='新文案，使用 @任务01-P1.png 和 @任务01-P2.png'
        saved=service.save_draft(batch['id'],modified,[]);enqueue(service,saved,[key]);enqueue(service,saved,[key])
        current=service.get(batch['id']);versions=current['items'][0]['versions'];assert len(versions)==3
        assert versions[0]['snapshot']['prompt']!=versions[1]['snapshot']['prompt']
        assert not current['items'][1]['versions']
        for index in range(3):
            until(lambda:len(jobs.calls)==index+1);job=list(jobs.rows)[index];jobs.finish(job)
        done=wait(service,batch['id'],'completed');assert len(jobs.calls)==3 and [v['number'] for v in done['items'][0]['versions']]==[1,2,3]
        assert '<Picture 1>' in jobs.calls[1]['user_brief'] and '@任务' not in jobs.calls[1]['user_brief']
        with zipfile.ZipFile(service.export(batch['id'])) as archive:
            assert archive.testzip() is None
            summary=archive.read(done['folder']+'/文档/提示词文档.md').decode('utf-8');assert '任务01 · V3' in summary and '新文案' in summary
            for version in done['items'][0]['versions']:
                path=version['artifacts']['video'];assert path.endswith('任务01-P1-P2.mp4');assert archive.read(done['folder']+'/'+path)==b'unit-test-video'
        assert done['archive_files']
    finally:service.close()


def test_pause_finishes_current_and_restart_recovers_reserved_version(tmp_path):
    service,jobs=manager(tmp_path,False);data,files=draft();batch=service.create(data,files);keys=[i['key'] for i in batch['items']];enqueue(service,batch,keys)
    try:
        until(lambda:len(jobs.calls)==1);service.control(batch['id'],'pause');jobs.finish(next(iter(jobs.rows)));until(lambda:service.get(batch['id'])['completed_versions']==1);assert len(jobs.calls)==1
        service.close();service=VersionedBatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=optimize,poll_seconds=.01)
        assert service.get(batch['id'])['status']=='paused';service.control(batch['id'],'resume');until(lambda:len(jobs.calls)==2);jobs.finish(list(jobs.rows)[1]);wait(service,batch['id'],'completed');assert len(jobs.calls)==2
    finally:service.close()


def test_stale_draft_unknown_mentions_and_unwritten_upload_are_rejected(tmp_path):
    service,jobs=manager(tmp_path)
    try:
        data,files=draft();batch=service.create(data,files);changed=copy.deepcopy(data);changed.update(expected_revision=0,draft_request_id=str(uuid.uuid4()));changed['items'][0]['prompt']='@任务01-P99.png'
        saved=service.save_draft(batch['id'],changed,[])
        with pytest.raises(ValueError,match='其他窗口'):service.save_draft(batch['id'],{**changed,'draft_request_id':str(uuid.uuid4())},[])
        with pytest.raises(ValueError,match='未添加'):enqueue(service,saved,[saved['items'][0]['key']])
        assert not jobs.calls
        assert video_stem('任务04',[{'slot':1},{'slot':3}])=='任务04-P1-P3'
    finally:service.close()


def test_old_completed_batch_upgrade_preserves_original_video(tmp_path):
    service,jobs=manager(tmp_path)
    try:
        data,files=inputs(1);batch=service.create(data,files);service.control(batch['id'],'start');done=wait(service,batch['id'],'completed');old=Path(done['directory'])/'视频/1.mp4';assert old.is_file()
        upgraded=service.get(batch['id']);row=upgraded['items'][0]
        service.enqueue(batch['id'],{'request_id':str(uuid.uuid4()),'expected_revision':0,'task_keys':[row['key']]});done=wait(service,batch['id'],'completed')
        assert old.read_bytes()==b'unit-test-video' and len(done['items'][0]['versions'])==2
        assert done['items'][0]['versions'][0]['artifacts']['video']=='视频/1.mp4'
    finally:service.close()


def test_display_progress_survives_stage_reset_and_reopen(tmp_path):
    service,jobs=manager(tmp_path,False)
    try:
        data,files=draft();batch=service.create(data,files);enqueue(service,batch,[batch['items'][0]['key']]);until(lambda:bool(jobs.rows));job=next(iter(jobs.rows));jobs.rows[job]['progress']=85
        assert service.get(batch['id'])['items'][0]['versions'][0]['progress']==85
        jobs.rows[job]['progress']=0
        assert service.get(batch['id'])['items'][0]['versions'][0]['progress']==85
        service.control(batch['id'],'pause');service.close();service=VersionedBatchTasks(jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=optimize,poll_seconds=.01)
        assert service.get(batch['id'])['items'][0]['versions'][0]['progress']==85
    finally:service.close()


def test_old_unstarted_batch_only_runs_explicitly_selected_task(tmp_path):
    service,jobs=manager(tmp_path)
    try:
        data,files=inputs(2);batch=service.create(data,files);assert all(not item['versions'] for item in batch['items'])
        service.enqueue(batch['id'],{'request_id':str(uuid.uuid4()),'task_keys':[batch['items'][0]['key']],'expected_revision':0})
        done=wait(service,batch['id'],'completed');assert len(jobs.calls)==1 and len(done['items'][0]['versions'])==1 and not done['items'][1]['versions']
        assert done['items'][0]['versions'][0]['number']==1
    finally:service.close()


def test_saving_legacy_view_does_not_invalidate_unchanged_completed_tasks(tmp_path):
    service,jobs=manager(tmp_path)
    try:
        data,files=inputs(2);batch=service.create(data,files);service.control(batch['id'],'start');done=wait(service,batch['id'],'completed')
        metadata={'draft_request_id':str(uuid.uuid4()),'expected_revision':0,'name':done['name'],'settings':done['settings'],'document_text':done['document_text'],'assets':done['assets'],'items':done['items']}
        saved=service.save_draft(done['id'],metadata,[]);assert saved['completed']==2 and all(item['revision']==0 for item in saved['items'])
        enqueue(service,saved,[saved['items'][0]['key']]);done=wait(service,batch['id'],'completed');assert done['completed']==2 and len(jobs.calls)==3
    finally:service.close()


def test_completed_results_survive_earlier_metadata_only_revision_changes(tmp_path):
    service,jobs=manager(tmp_path)
    try:
        data,files=draft();batch=service.create(data,files);enqueue(service,batch,[batch['items'][0]['key']]);done=wait(service,batch['id'],'completed')
        with service.lock:
            stored=service._get(batch['id']);stored['items'][0]['revision']+=1;service._save(stored)
        view=service.get(batch['id']);assert view['items'][0]['status']=='completed' and view['completed']==1
        with service.lock:
            stored=service._get(batch['id']);stored['items'][0]['prompt']='真正修改后的文案';service._save(stored)
        view=service.get(batch['id']);assert view['items'][0]['status']=='pending' and len(view['items'][0]['versions'])==1
        assert view['items'][0]['versions'][0]['artifacts']==done['items'][0]['versions'][0]['artifacts']
    finally:service.close()




def test_versioned_batch_uses_lan_queue_and_archives_or_cancels(tmp_path):
    from app.lan import LanRuntime

    jobs = FakeJobs(tmp_path / 'generated', auto=False)
    runtime = LanRuntime(tmp_path, jobs, input_dir=tmp_path / 'input', output_dir=jobs.output)
    runtime.config.save({'server_enabled': True, 'cluster_only': True})
    owner = {'device_id': 'client', 'device_name': '客户机', 'user_name': '测试用户'}

    def unexpected_local_start():
        pytest.fail('局域网版本任务不应启动本机后端')

    service = VersionedBatchTasks(jobs, root=tmp_path, output_dir=jobs.output, input_dir=tmp_path / 'input',
                                  optimize=optimize, poll_seconds=.01, ensure_backend=unexpected_local_start,
                                  lan_runtime=lambda: runtime)
    try:
        data, files = draft()
        batch = service.create(data, files, lan_owner=owner)
        keys = [item['key'] for item in batch['items']]
        enqueue(service, batch, keys)
        until(lambda: bool(runtime.store.rows('tasks')))
        queued = runtime.store.rows('tasks')[0]
        assert queued['owner_id'] == owner['device_id'] and queued['status'] == 'queued'
        assert queued['payload']['assistant_prepared']
        assert not jobs.calls

        # 模拟执行节点完成并归档，版本结果从协作作品读取实际文件。
        source = tmp_path / 'worker-result.mp4'
        content = b'from-cluster'
        source.write_bytes(content)
        work = runtime.storage.publish(source, {
            'id': uuid.uuid4().hex, 'job_id': queued['id'], 'task_kind': 'video', 'media_type': 'video',
            'source_filename': source.name, 'source_node': 'http://cluster-node',
            'owner_id': owner['device_id'], 'device_name': owner['device_name'], 'user_name': owner['user_name'],
            'created_at': queued['created_at'],
        })
        runtime.store.save('tasks', queued['id'], {**queued, 'status': 'done', 'works': [work], 'output': work['output']})
        until(lambda: len(runtime.store.rows('tasks')) == 2)
        current = service.get(batch['id'])
        version = current['items'][0]['versions'][0]
        assert version['status'] == 'completed'
        assert (Path(current['directory']) / version['artifacts']['video']).read_bytes() == content

        service.control(batch['id'], 'stop')
        until(lambda: service.get(batch['id'])['items'][1]['versions'][0]['status'] == 'canceled')
        second = next(row for row in runtime.store.rows('tasks') if row['id'] != queued['id'])
        assert second['status'] == 'canceled' and not jobs.calls
    finally:
        service.close()
        runtime.broker.stop()
