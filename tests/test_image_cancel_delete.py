"""真实执行循环的定向停止、排队退出、删除持久化与并发快照保护。"""
import copy
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.image_studio import ImageJobCanceled, ImageRequest, ImageStudio
from app.process_lock import InterProcessLock
from tests.test_image_studio import png, studio
from tests.test_qwen_keys import api_for


def finished(studio, job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = studio.get('jobs', job_id)
        if job['status'] in {'completed', 'failed', 'canceled'}:
            return job
        time.sleep(.02)
    raise AssertionError('任务未进入终态')


def test_recipe_client_uses_atomic_targeted_cancel_instead_of_global_interrupt():
    from app.workflow_runtime import RecipeClient
    client = RecipeClient.__new__(RecipeClient)
    client._post_json = Mock(return_value={'cancelled': True})
    assert client.cancel_prompt('own-prompt') is True
    client._post_json.assert_called_once_with('/api/jobs/own-prompt/cancel', b'{}')


@pytest.mark.parametrize('status', ['completed', 'failed', 'canceled', 'queued', 'running'])
def test_delete_last_image_clears_only_finished_task(studio, status):
    images = [{'id': letter * 32, 'job_id': 'batch'} for letter in ['a', 'b']]
    for image in images:
        studio.save('images', image)
        (studio.directory / (image['id'] + '.png')).write_bytes(png())
    studio.save('jobs', {'id': 'batch', 'status': status, 'images': images,
                         'completed': 2, 'total': 2, 'prompt': '保留原始元数据'})
    studio.delete_image(images[0]['id'])
    assert [job['id'] for job in studio.list('jobs')] == ['batch']
    studio.delete_image(images[1]['id'])
    assert bool(studio.list('jobs')) == (status in {'queued', 'running'})
    assert studio.get('jobs', 'batch')['prompt'] == '保留原始元数据'


def test_cancel_queued_never_enters_generator(studio):
    release = threading.Event()
    blocker = studio.executor.submit(release.wait, 5)
    try:
        job = studio.create(ImageRequest(prompt='排队取消', size='512x512', n=4))
        result = studio.cancel(job['id'])
        assert result['status'] == 'canceled'
        assert studio.cancel(job['id'])['status'] == 'canceled'
    finally:
        release.set()
        blocker.result(5)
    studio.executor.submit(lambda: None).result(5)
    studio.execute.assert_not_called()
    assert studio.list('images') == []


def test_cancel_waiting_for_gpu_releases_ticket_without_waiting_for_video(studio, monkeypatch):
    from app.gpu_scheduler import reserve_video, finish_video
    directory = studio.directory.parent
    reserve_video(directory, 'video')
    try:
        job = studio.create(ImageRequest(prompt='等待 GPU', size='512x512'))
        deadline = time.monotonic() + 5
        while not list((directory / 'runtime/image-priority').glob('*.json')):
            assert time.monotonic() < deadline
            time.sleep(.01)
        studio.cancel(job['id'])
        assert finished(studio, job['id'])['status'] == 'canceled'
        assert not list((directory / 'runtime/image-priority').glob('*.json'))
        studio.execute.assert_not_called()
    finally:
        finish_video(directory, 'video')


def test_lock_wait_can_be_canceled_and_file_handle_is_closed(tmp_path):
    canceled = threading.Event()
    def check():
        if canceled.is_set():
            raise ImageJobCanceled()
    with InterProcessLock(tmp_path / 'gpu.lock', 1):
        canceled.set()
        with pytest.raises(ImageJobCanceled), InterProcessLock(tmp_path / 'gpu.lock', 5, check):
            pytest.fail('取消后不能获得锁')
    (tmp_path / 'gpu.lock').unlink()


def test_cancel_during_preparation_never_submits_to_backend(studio, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    def optimize(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return {'prompt': 'ready', 'optimizer': {'source': 'assistant'}, 'reference_map': []}
    monkeypatch.setattr('app.image_studio.optimize_image_prompt', optimize)
    job = studio.create(ImageRequest(prompt='准备时取消', size='512x512', optimize_prompt=True))
    try:
        assert entered.wait(5)
        result = studio.cancel(job['id'])
        assert result['cancel_requested'] and result['status'] != 'canceled'
    finally:
        release.set()
    assert finished(studio, job['id'])['status'] == 'canceled'
    studio.execute.assert_not_called()


@pytest.mark.parametrize('backend_pending', [False, True])
def test_running_execute_stops_exact_prompt_and_no_next_image(studio, monkeypatch, backend_pending):
    monkeypatch.setattr('websockets.sync.client.connect', Mock(side_effect=OSError('no ws')))
    submitted, stopped, allow_exit = threading.Event(), threading.Event(), threading.Event()
    original_get = studio.comfy._get_json
    info = original_get.return_value
    prompt = 'own-prompt'
    def post(path, body):
        assert path == '/prompt'
        submitted.set()
        return {'prompt_id': prompt}
    def get(path, **kwargs):
        if path.startswith('/history/'):
            return {}
        if path == '/queue':
            return {'queue_running': [[0, 'other-prompt']] + ([] if backend_pending or allow_exit.is_set() else [[1, prompt]]),
                    'queue_pending': [[2, prompt]] if backend_pending and not allow_exit.is_set() else []}
        return info
    def cancel(prompt_id):
        assert prompt_id == prompt
        stopped.set()
        return True
    studio.comfy._post_json.side_effect = post
    studio.comfy._get_json.side_effect = get
    studio.comfy.cancel_prompt.side_effect = cancel
    studio.execute = ImageStudio.execute.__get__(studio)
    job = studio.create(ImageRequest(prompt='采样取消', size='512x512', n=4))
    try:
        assert submitted.wait(5)
        studio.cancel(job['id'])
        assert stopped.wait(5)
        assert studio.get('jobs', job['id'])['status'] != 'canceled'
    finally:
        allow_exit.set()
    result = finished(studio, job['id'])
    assert result['status'] == 'canceled', result
    assert result['images'] == [] and result['completed'] == 0
    assert studio.comfy._post_json.call_count == 1
    studio.comfy.cancel_prompt.assert_called_once_with(prompt)


def test_cancel_failure_is_not_reported_as_stopped_and_can_retry(studio, monkeypatch):
    monkeypatch.setattr('websockets.sync.client.connect', Mock(side_effect=OSError('no ws')))
    entered = threading.Event()
    info = studio.comfy._get_json.return_value
    studio.comfy._post_json.side_effect = lambda *args: entered.set() or {'prompt_id': 'own'}
    studio.comfy._get_json.side_effect = lambda path, **kw: {} if path.startswith('/history/') else {'queue_running': [[0, 'own']]} if path == '/queue' else info
    studio.comfy.cancel_prompt.side_effect = OSError('backend offline')
    studio.execute = ImageStudio.execute.__get__(studio)
    job = studio.create(ImageRequest(prompt='停止失败', size='512x512'))
    assert entered.wait(5)
    studio.cancel(job['id'])
    studio.executor.submit(lambda: None).result(5)
    result = studio.get('jobs', job['id'])
    assert result['phase'] == 'cancel_failed' and result['status'] != 'canceled'
    studio.comfy.cancel_prompt.side_effect = None
    studio.comfy._get_json.side_effect = lambda *a, **kw: {'queue_running': [[0, 'other']]}
    assert studio.cancel(job['id'])['status'] == 'canceled'


def test_delete_partial_image_cannot_return_in_worker_snapshot(studio):
    job = {'id': 'job', 'status': 'running', 'images': []}
    studio.save('jobs', job)
    item = {'id': 'a'*32, 'job_id': job['id']}
    studio.save('images', item)
    (studio.directory / f'{item["id"]}.png').write_bytes(png())
    job['images'] = [item]
    studio.save('jobs', job)
    stale = copy.deepcopy(job)
    studio.delete_image(item['id'])
    studio.save('jobs', stale)
    assert studio.get('jobs', job['id'])['images'] == []
    assert not (studio.directory / f'{item["id"]}.png').exists()


def test_image_deletion_rolls_back_when_file_is_occupied(studio, monkeypatch):
    image = {'id': 'a' * 32, 'job_id': 'job'}
    studio.save('images', image)
    studio.save('jobs', {'id': 'job', 'status': 'done', 'images': [image]})
    path = studio.directory / f'{image["id"]}.png'
    path.write_bytes(png())
    with monkeypatch.context() as mocked:
        mocked.setattr(Path, 'unlink', Mock(side_effect=PermissionError('fixture file is busy')))
        with pytest.raises(HTTPException) as error:
            studio.delete_image(image['id'])
    assert error.value.status_code == 409
    assert path.is_file()
    assert studio.get('images', image['id']) == image
    assert studio.get('jobs', 'job')['images'] == [image]
    studio.delete_image(image['id'])
    assert studio.get('jobs', 'job')['images'] == []
    assert not path.exists()


def test_cancel_after_first_output_keeps_it_and_stops_rest_of_batch(studio):
    second, release = threading.Event(), threading.Event()
    calls = []
    def execute(graph, job):
        calls.append(graph)
        if len(calls) == 2:
            second.set()
            assert release.wait(5)
            studio.check_canceled(job)
        return png()
    studio.execute = execute
    job = studio.create(ImageRequest(prompt='保留已完成图片', size='512x512', n=4))
    try:
        assert second.wait(5)
        assert studio.get('jobs', job['id'])['completed'] == 1
        studio.cancel(job['id'])
    finally:
        release.set()
    result = finished(studio, job['id'])
    assert result['status'] == 'canceled' and result['completed'] == 1
    assert len(result['images']) == len(studio.list('images')) == 1
    assert studio.image_path(result['images'][0]['id']).is_file()
    assert len(calls) == 2


def test_routes_enforce_key_isolation_and_confirmation_of_stop_before_delete(studio, monkeypatch):
    a, b = studio.keys.create('A'), studio.keys.create('B')
    for key in (a, b):
        studio.save('jobs', {'id': key['id'], 'key_id': key['id'], 'status': 'running', 'images': []})
    with TestClient(api_for(studio, monkeypatch), base_url='http://server:7860', client=('198.51.100.10', 42000)) as client:
        headers = {'Authorization': 'Bearer ' + a['api_key']}
        own, other = f'/api/image-studio/jobs/{a["id"]}', f'/api/image-studio/jobs/{b["id"]}'
        assert client.post(own+'/cancel').status_code == 401
        assert client.post(other+'/cancel', headers=headers).status_code == 404
        assert client.delete(other, headers=headers).status_code == 404
        assert client.delete(own, headers=headers).status_code == 409
        assert client.post(own+'/cancel', headers=headers).json()['status'] == 'canceled'
        assert client.delete(own, headers=headers).status_code == 200
        assert client.get('/api/image-studio/jobs', headers=headers).json()['jobs'] == []
    assert studio.get('jobs', b['id'])['status'] == 'running'
