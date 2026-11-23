"""手选视频预设的真实下载、校验、恢复和 GPU 队列顺序，使用隔离小模型。"""
from contextlib import contextmanager
import copy
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import time
from unittest.mock import Mock

import pytest

from app.external_models import atomic_json
from app.h3_auto_acceleration import ensure_policy, automatic_default
from app.job_store import JobStore
from app.workflow_center import Center
from app.workflow_preparation import prepare_workflow_resources
from tests.test_h3_auto_acceleration import make_center, REFERENCE_WORKFLOW, runtime


@pytest.fixture
def manual_video(tmp_path, monkeypatch):
    start = Center.start
    jobs = make_center(tmp_path, monkeypatch)
    monkeypatch.setattr(Center, 'start', start)
    monkeypatch.setattr(jobs, 'gpu_memory_total_gb', lambda: 16)
    payload = next((tmp_path/'source').iterdir()).read_bytes()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    catalog_path = tmp_path/'scripts/workflow-model-catalog.json'
    catalog = json.loads(catalog_path.read_text(encoding='utf-8'))
    preset = copy.deepcopy(catalog['presets'][0])
    preset.update(id='manual-video', name='手选参考视频预设')
    catalog['presets'].append(preset)
    resource = next(r for r in catalog['resources'] if r['id'] == 'h3-ref-turbo4')
    resource['urls'] = [f'http://127.0.0.1:{server.server_port}/model']
    atomic_json(catalog_path, catalog)
    center = Center(tmp_path)
    manager = jobs.JobManager(store=JobStore(tmp_path/'jobs.sqlite3'), library=Mock(), migrate_legacy=False)
    manager._comfy = Mock()
    manager._comfy.startup_status.return_value = {}
    manager._comfy.supports_reference_streaming.return_value = True
    manager._executor.shutdown()
    manager._executor = Mock()
    data = {'workflow_id': 'manual-video', 'mode': 'references', 'prompt': 'A paper boat by a lake.',
            'duration': 2, 'resolution': '0.2MP 16:9 - 608x352', 'reference_images': ['1.jpg']}
    try:
        yield jobs, center, manager, data, payload, requests
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize('bad_hash', [False, True], ids=['download-on-submit', 'failed-hash-and-retry'])
def test_selected_missing_workflow_downloads_then_enters_gpu_queue(manual_video, monkeypatch, bad_hash):
    jobs, center, manager, data, payload, requests = manual_video
    catalog_path = center.root/'scripts/workflow-model-catalog.json'
    catalog = json.loads(catalog_path.read_text(encoding='utf-8'))
    resource = next(r for r in catalog['resources'] if r['id'] == 'h3-ref-turbo4')
    if bad_hash:
        resource['sha256'] = '0'*64
        atomic_json(catalog_path, catalog)
    entered = []

    @contextmanager
    def gpu_slot(*_args, **_kwargs):
        # 实际独立下载进程与哈希校验必须在占 GPU 前完成。
        from app.gpu_scheduler import videos_pending
        assert center.resources()['h3-ref-turbo4']['ready']
        assert videos_pending(center.root/'outputs')
        entered.append(True)
        yield

    monkeypatch.setattr(jobs, 'video_gpu_slot', gpu_slot)
    manager._run_locked = Mock()
    job = manager.create(data)
    assert job.workflow['id'] == 'manual-video'
    assert set(job.external_models['pending_workflow_resources']) == {'h3-ref-turbo4'}
    assert not center.task('h3-ref-turbo4').exists(), '请求校验和入队前不启动下载'
    from app.gpu_scheduler import videos_pending
    assert not videos_pending(center.root/'outputs'), '等待下载的任务不能阻塞图片使用 GPU'
    manager._run(*manager._executor.submit.call_args.args[1:])
    if bad_hash:
        failed = manager.get(job.id)
        assert failed.status == 'error' and failed.message == '工作流资源准备失败'
        assert 'SHA-256' in failed.error and not entered and not manager._run_locked.called
        resource['sha256'] = hashlib.sha256(payload).hexdigest()
        atomic_json(catalog_path, catalog)
        retry = manager.create(data)
        manager._run(*manager._executor.submit.call_args.args[1:])
        assert manager.get(retry.id).status != 'error'
    else:
        assert manager.get(job.id).status != 'error'
    assert entered == [True] and manager._run_locked.called
    ready = center.resources()['h3-ref-turbo4']
    assert Path(ready['path']).read_bytes() == payload
    count = len(requests)
    existing = manager.create(data)
    assert not existing.external_models.get('pending_workflow_resources')
    manager._run(*manager._executor.submit.call_args.args[1:])
    assert len(requests) == count, '已有资源不得重复下载'


def test_invalid_input_and_incompatible_route_do_not_download(manual_video):
    _, center, manager, data, _, requests = manual_video
    with pytest.raises(ValueError):
        manager.create({**data, 'duration': -1})
    with pytest.raises(ValueError, match='参考素材模式'):
        manager.create({**data, 'mode': 'keyframes'})
    assert not requests and not center.task('h3-ref-turbo4').exists()


@pytest.mark.parametrize('change', ['version', 'directory', 'cancel'])
def test_queued_snapshot_changes_and_cancellation_do_not_start_download(manual_video, change):
    _, center, manager, data, _, requests = manual_video
    job = manager.create(data)
    pending = job.external_models['pending_workflow_resources']
    if change == 'version':
        path = center.root/'scripts/workflow-model-catalog.json'
        catalog = json.loads(path.read_text(encoding='utf-8'))
        next(r for r in catalog['resources'] if r['id'] == 'h3-ref-turbo4')['version'] = 'changed'
        atomic_json(path, catalog)
    elif change == 'directory':
        center.change(lambda d: d['settings'].update(directory=str(center.root/'new-directory')))
    with pytest.raises((ValueError, RuntimeError, InterruptedError), match='版本|位置|取消'):
        prepare_workflow_resources(center.root, pending, lambda *_: None, lambda: change == 'cancel')
    assert not requests and not center.task('h3-ref-turbo4').exists()


def test_unknown_source_cannot_start_partial_downloads(manual_video):
    _, center, manager, data, _, requests = manual_video
    center.change(lambda d: d['resources'].update({'h3-ref-turbo4': {'blocked': True}}))
    with pytest.raises(ValueError, match='已核实的下载来源'):
        manager.create(data)
    assert not requests and not center.task('h3-ref-turbo4').exists()


def test_preparation_exposes_download_bytes_and_retry_reason(manual_video, monkeypatch):
    _, center, manager, data, _, _ = manual_video
    pending = manager.create(data).external_models['pending_workflow_resources']

    def start(self, id):
        atomic_json(self.task(id), {'state': 'downloading', 'updated': time.time(),
            'downloaded': 1048576, 'total': 2097152, 'speed': 0, 'error': '下载源连接超时'})

    messages = []
    monkeypatch.setattr(Center, 'start', start)
    # 停在第一条进度，避免真正发起网络请求。
    def emit(percent, message):
        messages.append((percent, message))
        raise InterruptedError('停止进度验证')

    with pytest.raises(InterruptedError, match='停止进度验证'):
        prepare_workflow_resources(center.root, pending, emit, lambda: False)
    assert '1.0/2.0 MB' in messages[0][1]
    assert '下载源连接超时' in messages[0][1]


def test_node_dependency_is_prepared_before_entering_gpu_queue(manual_video, monkeypatch):
    jobs, center, manager, data, payload, requests = manual_video
    item = center.resources()['h3-ref-turbo4']
    target = center.download_target(item)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    path = center.root/'scripts/workflow-model-catalog.json'
    catalog = json.loads(path.read_text(encoding='utf-8'))
    next(w for w in catalog['presets'] if w['id']=='manual-video')['dependencies'] = ['moss-runtime']
    destination = center.root/'node-environment'
    catalog['resources'].append({'id':'moss-runtime','name':'工作流节点依赖','kind':'moss-runtime',
        'family':'通用','category':'节点依赖','category_dir':'runtime','version':'fixture',
        'filename':'nodes.zip','bytes':100,'sha256':'a'*64,'urls':['https://example.invalid/nodes.zip'],
        'path':str(destination)})
    atomic_json(path, catalog)
    installed = []
    monkeypatch.setattr('app.moss_runtime.available', lambda *_: bool(installed))

    def install_dependencies(self, id, *_args, **_kwargs):
        assert id == 'moss-runtime'
        destination.mkdir()
        installed.append(id)

    monkeypatch.setattr(Center, 'start', install_dependencies)

    @contextmanager
    def gpu_slot(*_args, **_kwargs):
        assert installed == ['moss-runtime'] and destination.is_dir()
        yield

    monkeypatch.setattr(jobs, 'video_gpu_slot', gpu_slot)
    manager._run_locked = Mock()
    job = manager.create(data)
    assert set(job.external_models['pending_workflow_resources']) == {'moss-runtime'}
    manager._run(*manager._executor.submit.call_args.args[1:])
    assert manager._run_locked.called and manager.get(job.id).status != 'error' and not requests


def test_cancel_during_resource_wait_keeps_canceled_task_out_of_gpu_queue(manual_video, monkeypatch):
    jobs, center, manager, data, _, _ = manual_video
    original_start = Center.start
    monkeypatch.setattr(Center, 'start', lambda self,id: original_start(self,id,spawn=False))
    slot = Mock(side_effect=AssertionError('canceled job must not enter GPU queue'))
    monkeypatch.setattr(jobs, 'video_gpu_slot', slot)
    job = manager.create(data)
    progress = manager._model_progress

    def cancel_after_progress(id, *args):
        progress(id, *args)
        manager.cancel(id)

    manager._model_progress = cancel_after_progress
    manager._run(*manager._executor.submit.call_args.args[1:])
    assert manager.get(job.id).status == 'canceled' and not slot.called


def test_user_acceleration_is_independent_of_gpu_workflow_strategy(tmp_path):
    runtime(tmp_path)
    ensure_policy(tmp_path, vram_gb=8)
    path = tmp_path/'config/control-panel-settings.json'
    settings = json.loads(path.read_text(encoding='utf-8'))
    assert settings['acceleration_mode'] == 'sage_attention'
    settings.update(acceleration_mode='standard', sage_attention_enabled=False)
    atomic_json(path, settings)
    for vram, workflow in ((8, REFERENCE_WORKFLOW), (24, '__legacy__'), (12, REFERENCE_WORKFLOW)):
        policy = ensure_policy(tmp_path, vram_gb=vram)
        assert automatic_default(tmp_path, 'references', state=policy) == workflow
        assert json.loads(path.read_text(encoding='utf-8'))['acceleration_mode'] == 'standard'


def test_previous_automatic_policy_migrates_without_losing_manual_default(tmp_path):
    runtime(tmp_path)
    atomic_json(tmp_path/'config/control-panel-settings.json', {'acceleration_mode': 'standard', 'default_steps': 23})
    atomic_json(tmp_path/'config/h3-auto-acceleration.json', {'version': 1, 'automatic': True,
        'manual': False, 'applied_mode': 'standard', 'previous_default': ''})
    policy = ensure_policy(tmp_path, vram_gb=8)
    assert policy['automatic'] and policy['effective_mode'] == 'sage_attention'
    atomic_json(tmp_path/'config/workflow-center.json', {'defaults': {'视频': 'manual-flow'}})
    policy = ensure_policy(tmp_path, vram_gb=24)
    assert not policy['automatic'] and policy['manual_workflow']
    assert json.loads((tmp_path/'config/control-panel-settings.json').read_text())['default_steps'] == 23
