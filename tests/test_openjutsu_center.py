from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import openjutsu_center as center


def manager(tmp_path):
    clone = Mock()
    clone.root = tmp_path
    clone.asset.side_effect = lambda key, kind: {'id': key, 'kind': kind, 'duration': 5, 'file': 'asset.mp4'}
    return center.OpenjutsuManager(clone, Mock())


def request():
    return {'source_id': 'source', 'pictures': [{'id': 'photo'}], 'length': 2.5}


def test_submit_validates_assets_and_persists_immutable_snapshot(tmp_path):
    service = manager(tmp_path)
    data = request()
    with patch.object(service.executor, 'submit'):
        task = service.submit(data)
    data['pictures'][0]['id'] = 'changed'
    assert service.get(task['id'])['request']['pictures'][0]['id'] == 'photo'
    service.clone.asset.assert_any_call('source', 'video')
    service.clone.asset.assert_any_call('photo', 'image')
    restarted = center.OpenjutsuManager(service.clone, Mock())
    assert restarted.get(task['id'])['status'] == 'error'
    assert '重启' in restarted.get(task['id'])['message']


def test_region_snapshot_persists_and_checks_actual_source_length(tmp_path):
    service = manager(tmp_path)
    paint = [{'frame': 119, 'width': 16, 'height': 8, 'runs': [0, 3]}]
    data = {'source_id': 'source', 'mode': 'object', 'pictures': [], 'target': 'person',
            'change_to': 'red coat', 'length': 0, 'paint': paint}
    with patch.object(service.executor, 'submit'):
        task = service.submit(data)
    paint[0]['runs'][1] = 6
    assert service.get(task['id'])['request']['paint'][0]['runs'] == [0, 3]
    restarted = center.OpenjutsuManager(service.clone, Mock())
    assert restarted.get(task['id'])['request']['paint'][0]['runs'] == [0, 3]
    data['paint'][0]['frame'] = 120
    with patch.object(service.executor, 'submit') as submit, pytest.raises(ValueError, match='片段内'):
        service.submit(data)
    submit.assert_not_called()


@pytest.mark.parametrize('change', [{'start': 6}, {'start': 4, 'length': 3}, {'length': 1}, {'pictures': []}])
def test_invalid_source_interval_never_enters_executor(tmp_path, change):
    service = manager(tmp_path)
    with patch.object(service.executor, 'submit') as submit, pytest.raises(ValueError):
        service.submit({**request(), **change})
    submit.assert_not_called()
    assert service.tasks == {}


def test_cancel_requires_backend_confirmation_and_never_global_interrupt(tmp_path):
    service = manager(tmp_path)
    with patch.object(service.executor, 'submit'):
        task = service.submit(request())
    service.update(task['id'], status='running', prompt_id='owned-prompt')
    result = service.cancel(task['id'])
    assert result['status'] == 'running'
    assert result['cancel_requested']
    service.comfy.cancel_prompt.assert_called_once_with('owned-prompt')
    service.comfy._post_json.assert_not_called()


def test_result_selection_only_uses_current_final_node_and_rejects_path_escape(tmp_path):
    output = tmp_path / 'comfy'
    output.mkdir()
    (output / 'final.mp4').write_bytes(b'final')
    (output / 'intermediate.mp4').write_bytes(b'wrong')
    folder = tmp_path / 'task'
    folder.mkdir()
    graph = {'final': {'class_type': 'MiniMaxH3ChainAssemble', 'inputs': {}}}
    history = {'outputs': {'intermediate': {'images': [{'filename': 'intermediate.mp4', 'type': 'output'}]},
                           'final': {'videos': [{'filename': 'final.mp4', 'type': 'output'}]}}}
    with patch.object(center, 'COMFY_OUTPUT_DIR', output):
        assert center.OpenjutsuManager.result_file(history, graph, folder).read_bytes() == b'final'
        history['outputs']['final']['videos'][0]['subfolder'] = '..'
        with pytest.raises(ValueError, match='路径无效'):
            center.OpenjutsuManager.result_file(history, graph, folder)
        with pytest.raises(ValueError, match='没有登记'):
            center.OpenjutsuManager.result_file({'outputs': {}}, graph, folder)


def test_http_routes_store_errors_and_media_states(tmp_path):
    clone = manager(tmp_path).clone
    app = FastAPI()
    service = center.install_routes(app, clone, Mock())
    with TestClient(app) as client, patch.object(service.executor, 'submit'):
        assert client.get('/api/clone/openjutsu/config').json()['engine'] == 'openjutsu'
        assert client.post('/api/clone/openjutsu/tasks', json={}).status_code == 400
        task = client.post('/api/clone/openjutsu/tasks', json=request()).json()
        assert client.get('/api/clone/openjutsu/tasks').json()['items'][0]['id'] == task['id']
        assert client.get('/api/clone/openjutsu/tasks/'+task['id']+'/media').status_code == 404
        assert client.get('/api/clone/openjutsu/tasks/missing').status_code == 400


def test_finished_video_enters_existing_work_library_with_edit_snapshot(tmp_path):
    service = manager(tmp_path)
    with patch.object(service.executor, 'submit'):
        task = service.submit(request())
    video = tmp_path / 'result.mp4'
    video.write_bytes(b'video')
    with patch.object(center, 'WEB_OUTPUT_DIR', tmp_path / 'web'):
        output = service.publish_work(task['id'], video, {'width': 384, 'height': 256, 'duration': 2.33})
        assert output.startswith('/outputs/clone-')
        item = service.clone.jobs._library.add.call_args.args[0]
        assert item.prompt_plan['clone_request']['pictures'][0]['id'] == 'photo'
        assert item.mode == 'openjutsu'
        service.publish_work(task['id'], video, {'width': 384, 'height': 256, 'duration': 2.33})
        service.clone.jobs._library.add.assert_called_once()


def test_elapsed_seconds_persist_only_from_actual_generation_start(tmp_path):
    service = manager(tmp_path)
    with patch.object(service.executor, 'submit'), patch.object(center.time, 'time', return_value=1000):
        task = service.submit(request())
    service.update(task['id'], status='running', started_at=1200)
    service.update(task['id'], status='done', completed_at=1505)
    assert service.get(task['id'])['elapsed_seconds'] == 305
    restarted = center.OpenjutsuManager(service.clone, Mock())
    assert restarted.get(task['id'])['elapsed_seconds'] == 305
    with patch.object(service.executor, 'submit'):
        queued = service.submit(request())
    service.update(queued['id'], status='canceled', completed_at=1600)
    assert 'elapsed_seconds' not in service.get(queued['id'])


def test_thumbnail_only_reads_current_completed_task_and_uses_existing_cache(tmp_path):
    clone = manager(tmp_path).clone
    app = FastAPI()
    service = center.install_routes(app, clone, Mock())
    with TestClient(app) as client, patch.object(service.executor, 'submit'):
        task = service.submit(request())
        url = '/api/clone/openjutsu/tasks/'+task['id']+'/thumbnail'
        assert client.get(url).status_code == 404
        folder = service.root/task['id']
        folder.mkdir()
        (folder/'result.mp4').write_bytes(b'video')
        image = tmp_path/'preview.jpg'
        image.write_bytes(b'jpeg')
        service.update(task['id'], status='done', completed_at=1600)
        with patch('app.thumbnails.video_thumbnail', return_value=image) as thumbnail:
            response = client.get(url)
            assert response.status_code == 200 and response.content == b'jpeg'
            assert response.headers['content-type'] == 'image/jpeg'
            thumbnail.assert_called_once_with(folder/'result.mp4')
        assert client.get('/api/clone/openjutsu/tasks/../thumbnail').status_code != 200


def test_upscale_reuses_existing_engine_and_is_deduplicated_and_restart_safe(tmp_path):
    service = manager(tmp_path)
    with patch.object(service.executor, 'submit'):
        task = service.submit(request())
    with pytest.raises(ValueError):
        service.request_upscale(task['id'])
    service.update(task['id'], status='done', completed_at=1600,
                   result={'video': '/original.mp4', 'output': '/outputs/original.mp4'})
    with patch.object(service.upscale_executor, 'submit') as submit:
        assert service.request_upscale(task['id'])['upscale_status'] == 'running'
        service.request_upscale(task['id'])
        submit.assert_called_once()
    restarted = center.OpenjutsuManager(service.clone, Mock())
    assert restarted.get(task['id'])['upscale_status'] == 'failed'
    output = tmp_path/'enhanced.mp4'
    output.write_bytes(b'video')
    with patch.object(center, 'WEB_OUTPUT_DIR', tmp_path), \
         patch('app.upscale_task.upscale_saved_video', return_value=output) as upscale, \
         patch('app.clone_center.probe', return_value={'width': 768, 'height': 512}):
        service.run_upscale(task['id'])
    upscale.assert_called_once_with('original.mp4')
    result = service.get(task['id'])
    assert result['upscale_status'] == 'done'
    assert result['result']['video'] == '/original.mp4'
    assert result['result']['upscaled_video'] == '/outputs/enhanced.mp4'
    service.comfy.run_prompt.assert_not_called()


def test_upscale_failure_keeps_original_and_allows_retry(tmp_path):
    service = manager(tmp_path)
    with patch.object(service.executor, 'submit'):
        task = service.submit(request())
    service.update(task['id'], status='done', result={'video': '/original.mp4', 'output': '/outputs/original.mp4'})
    with patch('app.upscale_task.upscale_saved_video', side_effect=RuntimeError('engine offline')):
        service.run_upscale(task['id'])
    result = service.get(task['id'])
    assert result['status'] == 'done' and result['upscale_status'] == 'failed'
    assert result['result']['video'] == '/original.mp4'
    with patch.object(service.upscale_executor, 'submit'):
        assert service.request_upscale(task['id'])['upscale_status'] == 'running'


def test_source_clip_uses_saved_interval_and_variant_rejects_path_escape(tmp_path):
    service = manager(tmp_path)
    with patch.object(service.executor, 'submit'):
        task = service.submit({**request(), 'start': 1})
    with patch('app.clone_center.asset_reference_clip', return_value=tmp_path/'clip.mp4') as clip:
        assert service.source_clip(task['id']) == tmp_path/'clip.mp4'
        clip.assert_called_once_with(service.clone, 'source', 1.0, 3.5)
    service.update(task['id'], status='done', result={'upscaled_video': '/outputs/../secret.mp4'})
    with pytest.raises(ValueError):
        service.variant_file(task['id'], 'upscaled')


def test_unified_history_keeps_legacy_records_and_uses_exact_saved_video(tmp_path):
    import threading
    service=manager(tmp_path)
    legacy={'id':'a'*32,'kind':'generate','status':'done','created_at':1,'updated_at':10,
            'request':{'source_id':'source','start':1,'end':4},'result':{'video':'/outputs/saved.mp4'}}
    service.clone.tasks={legacy['id']:legacy}
    service.clone.lock=threading.RLock()
    service.clone.get.side_effect=lambda key:service.clone.tasks[key]
    with patch.object(service.executor,'submit'):
        newer=service.submit(request())
    items=service.list_tasks()
    assert {task['id'] for task in items}=={legacy['id'],newer['id']}
    assert service.get(legacy['id'])['engine']=='legacy'
    assert 'engine' not in legacy
    (tmp_path/'saved.mp4').write_bytes(b'original')
    with patch.object(center,'WEB_OUTPUT_DIR',tmp_path):
        assert service.variant_file(legacy['id'],'original').read_bytes()==b'original'
    folder=tmp_path/'legacy'
    folder.mkdir()
    (folder/'clip.mp4').write_bytes(b'source')
    service.clone.folder.return_value=folder
    assert service.source_clip(legacy['id']).read_bytes()==b'source'
