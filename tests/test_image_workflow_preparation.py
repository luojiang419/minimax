"""图片工作流通过真实 HTTP 补齐、校验及复用；验证下载先于 GPU，不执行推理。"""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
from unittest.mock import Mock

import pytest

from app.external_models import atomic_json
from app.image_studio import ImageRequest
from app.workflow_center import Center
from tests.test_image_studio import studio
from tests.test_workflow_center import center, weight


@pytest.fixture
def missing_image(studio, center, monkeypatch):
    instance, files, preset = center
    monkeypatch.setattr('app.config.COMFY_DIR', instance.model_root.parent)
    monkeypatch.setattr(studio, 'status', lambda *args, **kwargs: {'ready': True})
    # 仅缺主模型，编码器/VAE 引用原文件，禁止重复下载或改写。
    data = instance.load()
    data['resources'] = {id: {'path': str(path)} for id, path in zip(('enc', 'vae'), files[1:])}
    data['defaults']['图片'] = preset['id']
    atomic_json(instance.file, data)
    payload = files[0].read_bytes()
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
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    catalog = instance.catalog()
    catalog['resources'][0]['urls'] = [f'http://127.0.0.1:{server.server_port}/model']
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    studio.executor.shutdown()
    studio.executor = Mock()
    try:
        yield studio, instance, payload, requests
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


def run(studio):
    studio.run(*studio.executor.submit.call_args.args[1:])


@pytest.mark.parametrize('selection', [{}, {'workflow_id': 'preset'}, {'model': 'workflow:preset'}, {'model': 'krea2'}])
def test_missing_image_downloads_before_gpu_and_reuses_verified_resource(missing_image, monkeypatch, selection):
    studio, center, payload, requests = missing_image
    entered = []

    @contextmanager
    def gpu_slot(*_args):
        assert center.resources()['main']['ready']
        assert center.download_target(center.resources()['main']).read_bytes() == payload
        entered.append(True)
        yield

    monkeypatch.setattr(studio, 'gpu_slot', gpu_slot)
    request = ImageRequest(prompt='窗边茶杯', size='512x512', **selection)
    job = studio.create(request)
    pending = job['workflow_settings']['pending_workflow_resources']
    assert set(pending) == {'main'}
    assert not center.task('main').exists(), '入队前只校验快照，不启动下载'
    run(studio)
    result = studio.get('jobs', job['id'])
    assert result['status'] == 'completed', result
    assert result['workflow']['id'] == 'preset' and entered == [True]
    assert requests
    count = len(requests)
    existing = studio.create(request)
    assert not existing['workflow_settings'].get('pending_workflow_resources')
    run(studio)
    assert studio.get('jobs', existing['id'])['status'] == 'completed'
    assert len(requests) == count
    assert Path(center.resources()['enc']['path']).parent.name == 'external-encoder'


def test_bad_sha_fails_without_gpu_and_resubmission_recovers(missing_image, monkeypatch):
    studio, center, payload, _ = missing_image
    path = center.root/'scripts/workflow-model-catalog.json'
    catalog = center.catalog()
    catalog['resources'][0]['sha256'] = '0'*64
    atomic_json(path, catalog)
    slot = Mock()
    monkeypatch.setattr(studio, 'gpu_slot', slot)
    request = ImageRequest(prompt='茶杯', workflow_id='preset', size='512x512')
    job = studio.create(request)
    run(studio)
    result = studio.get('jobs', job['id'])
    assert result['status'] == 'failed' and 'SHA-256' in result['error']
    slot.assert_not_called()
    studio.execute.assert_not_called()
    catalog['resources'][0]['sha256'] = hashlib.sha256(payload).hexdigest()
    atomic_json(path, catalog)
    monkeypatch.setattr(studio, 'gpu_slot', lambda *_: _slot())
    retry = studio.create(request)
    run(studio)
    assert studio.get('jobs', retry['id'])['status'] == 'completed'


@contextmanager
def _slot():
    yield


def test_cancel_waiting_for_resources_never_enters_gpu(missing_image, monkeypatch):
    studio, center, _, _ = missing_image
    studio.executor.submit.return_value.cancel.return_value = False

    def cancel_waiting(self, id):
        studio.cancel(job['id'])

    monkeypatch.setattr(Center, 'start', cancel_waiting)
    slot = Mock()
    monkeypatch.setattr(studio, 'gpu_slot', slot)
    job = studio.create(ImageRequest(prompt='茶杯', workflow_id='preset'))
    run(studio)
    assert studio.get('jobs', job['id'])['status'] == 'canceled'
    slot.assert_not_called()
    studio.execute.assert_not_called()


def test_unknown_source_rejected_without_download(missing_image):
    studio, center, _, requests = missing_image
    path = center.root/'scripts/workflow-model-catalog.json'
    catalog = center.catalog()
    catalog['resources'][0]['urls'] = []
    atomic_json(path, catalog)
    from fastapi import HTTPException
    with pytest.raises(HTTPException, match='已核实的下载来源'):
        studio.create(ImageRequest(prompt='茶杯', workflow_id='preset'))
    studio.executor.submit.assert_not_called()
    assert not requests


def test_http_selection_status_and_submission_accept_missing_resources(missing_image, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import image_studio as module

    studio, center, _, requests = missing_image
    monkeypatch.setattr(module, 'ImageStudio', lambda *_: studio)
    app = FastAPI()
    module.install_routes(app, Mock())
    with TestClient(app) as client:
        status = client.get('/api/image-studio/status?model=krea2&workflow_id=preset')
        assert status.status_code == 200 and status.json()['auto_prepare']
        assert not status.json()['ready'] and '自动下载' in status.json()['message']
        result = client.post('/api/image-studio/jobs', json={
            'workflow_id': 'preset', 'prompt': '茶杯', 'model': 'krea2', 'size': '512x512'})
        assert result.status_code == 202, result.text
        assert result.json()['workflow']['id'] == 'preset'
        assert not requests
        run(studio)
        assert client.get('/api/image-studio/jobs/'+result.json()['id']).json()['status'] == 'completed'


def test_image_node_dependencies_install_before_gpu(missing_image, monkeypatch):
    studio, center, payload, requests = missing_image
    target = center.download_target(center.resources()['main'])
    target.parent.mkdir(parents=True)
    target.write_bytes(payload)
    path = center.root/'scripts/workflow-model-catalog.json'
    catalog = center.catalog()
    destination = center.root/'nodes'
    catalog['presets'][0]['dependencies'] = ['moss-runtime']
    catalog['resources'].append({
        'id': 'moss-runtime', 'name': '节点依赖', 'kind': 'moss-runtime',
        'family': '通用', 'category': '节点依赖', 'category_dir': 'runtime', 'version': 'fixture',
        'filename': 'nodes.zip', 'bytes': 100, 'sha256': 'a'*64,
        'urls': ['https://example.invalid/nodes'], 'path': str(destination),
    })
    atomic_json(path, catalog)
    monkeypatch.setattr('app.moss_runtime.available', lambda *_: destination.is_dir())

    def install_nodes(self, id):
        assert id == 'moss-runtime'
        destination.mkdir()

    monkeypatch.setattr(Center, 'start', install_nodes)

    @contextmanager
    def gpu_slot(*_):
        assert destination.is_dir()
        yield

    monkeypatch.setattr(studio, 'gpu_slot', gpu_slot)
    job = studio.create(ImageRequest(prompt='茶杯', workflow_id='preset', size='512x512'))
    assert set(job['workflow_settings']['pending_workflow_resources']) == {'moss-runtime'}
    run(studio)
    assert studio.get('jobs', job['id'])['status'] == 'completed'
    assert not requests


def test_krea_reference_style_and_runtime_share_pending_snapshot(missing_image, monkeypatch):
    studio, center, _, _ = missing_image
    style = weight(center.root/'source', 'krea2_style_reference_lora.safetensors')
    path = center.root/'scripts/workflow-model-catalog.json'
    catalog = center.catalog()
    catalog['presets'][0].update(recipe='krea', dependencies=[])
    catalog['resources'] += [
        {'id': 'krea-style', 'name': 'Style LoRA', 'filename': style.name, 'family': 'Krea2',
         'category': 'LoRA', 'category_dir': 'loras', 'version': 'fixture', 'bytes': style.stat().st_size,
         'sha256': hashlib.sha256(style.read_bytes()).hexdigest(), 'urls': ['https://example.invalid/style']},
        {'id': 'workflow-runtime', 'name': '图片节点环境', 'kind': 'workflow-runtime',
         'family': '通用', 'category': '节点依赖', 'category_dir': 'runtime', 'version': 'fixture',
         'filename': 'nodes.zip', 'bytes': 100, 'sha256': 'a'*64,
         'urls': ['https://example.invalid/nodes'], 'path': str(center.root/'nodes')},
    ]
    atomic_json(path, catalog)
    monkeypatch.setattr('app.workflow_runtime.available', lambda *_: False)
    monkeypatch.setattr('app.workflow_prompt_resources.profile', lambda *_: None)
    workflow = center.resolve('preset', '图片', mode='references', prepare_missing=True)
    settings = workflow['settings']
    assert set(settings['pending_workflow_resources']) == {'main', 'krea-style', 'workflow-runtime'}
    assert settings['pending_workflow_resources']['krea-style']['component_roles'] == ['style']
    assert settings['components']['style'].endswith(style.name)
    text = center.resolve('preset', '图片', mode='text', prepare_missing=True)
    assert 'krea-style' not in text['settings']['pending_workflow_resources']
