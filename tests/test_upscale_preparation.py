"""超分按钮通过真实隔离 HTTP 下载模型，并在资源就绪后继续原任务。"""
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
from unittest.mock import Mock

import pytest

from app.external_models import atomic_json
from app.process_lock import InterProcessLock
from app.upscale_task import upscale_saved_video
from app.workflow_center import Center
from app.workflow_preparation import prepare_upscale_resources


@pytest.fixture
def resources(tmp_path, monkeypatch):
    monkeypatch.setattr('app.config.COMFY_DIR', tmp_path/'vendor/ComfyUI')
    payload = b'verified isolated upscale weights'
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
    catalog = {'resources': [], 'presets': []}
    for id in ('rife49', 'seed3fp8', 'seed-vae'):
        catalog['resources'].append({'id': id, 'name': id, 'filename': id+'.pth',
            'family': '后处理', 'category': '超分模型', 'category_dir': 'upscale',
            'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest(),
            'urls': [f'http://127.0.0.1:{server.server_port}/{id}'], 'version': 'fixture'})
    for id, kind in [('workflow-runtime', 'workflow-runtime'), ('moss-runtime', 'moss-runtime')]:
        target = tmp_path/id
        target.mkdir()
        catalog['resources'].append({'id': id, 'name': id, 'filename': 'nodes.zip', 'family': '通用',
            'category': '节点依赖', 'category_dir': id, 'kind': kind, 'path': str(target),
            'bytes': 100, 'sha256': 'a'*64, 'urls': ['https://example.invalid/nodes.zip'], 'version': 'fixture'})
    atomic_json(tmp_path/'scripts/workflow-model-catalog.json', catalog)
    monkeypatch.setattr('app.workflow_runtime.available', lambda root: not (root/'missing-workflow-runtime').exists())
    monkeypatch.setattr('app.moss_runtime.available', lambda root: not (root/'missing-moss-runtime').exists())
    try:
        yield Center(tmp_path), payload, requests
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize('engine,ids,runtime,module', [
    ('moody_fps', {'rife49'}, 'workflow-runtime', 'app.moody_video'),
    ('seedvr2', {'seed3fp8', 'seed-vae'}, 'moss-runtime', 'app.seedvr_video'),
])
def test_click_prepares_selected_engine_then_renders_and_reuses(resources, monkeypatch, engine, ids, runtime, module):
    center, payload, requests = resources
    folder = center.root/'outputs/web'
    folder.mkdir(parents=True)
    source = folder/'clip.mp4'
    source.write_bytes(b'original')
    settings = {'engine': engine, 'moody_fps': {'scale': 1.75, 'multiplier': 4, 'speed': 1}}
    missing = center.root/('missing-'+runtime)
    missing.touch()
    start = Center.start
    prepared = []

    def prepare(self, id, *args, **kwargs):
        # 模型下载及环境补齐均必须在保存视频的 GPU 锁外执行。
        with InterProcessLock(center.root/'outputs/runtime/clone-gpu.lock', 0):
            pass
        if id == runtime:
            missing.unlink()
            prepared.append(id)
        else:
            start(self, id, *args, **kwargs)

    monkeypatch.setattr(Center, 'start', prepare)
    monkeypatch.setattr('app.upscale_task.release_local_models_for_auxiliary', Mock())
    rendered = []

    def render(src, target, selected, *, root, emit):
        assert src == source and selected == settings and root == center.root
        current = center.resources()
        assert current[runtime]['ready'] and prepared == [runtime]
        for id in ids:
            assert Path(current[id]['path']).read_bytes() == payload
        with pytest.raises(TimeoutError), InterProcessLock(root/'outputs/runtime/clone-gpu.lock', 0):
            pass
        target.write_bytes(b'upscaled')
        rendered.append(True)

    monkeypatch.setattr(module+'.run', render)
    result = upscale_saved_video(source.name, root=center.root, settings=settings)
    assert result.read_bytes() == b'upscaled' and source.read_bytes() == b'original'
    assert set(requests) == {'/'+id for id in ids} and len(requests) == len(ids)
    assert len(rendered) == 1 and not list(folder.glob('*.partial.mp4'))
    prepare_upscale_resources(center.root, settings)
    # 已有成品直接返回，甚至不重复执行资源准备。
    monkeypatch.setattr('app.workflow_preparation.prepare_upscale_resources', Mock(side_effect=AssertionError('不应准备')))
    assert upscale_saved_video(source.name, root=center.root, settings=settings) == result
    assert len(rendered) == 1 and len(requests) == len(ids)


def test_bad_download_stops_inference_preserves_source_and_can_retry(resources, monkeypatch):
    center, payload, requests = resources
    catalog_path = center.root/'scripts/workflow-model-catalog.json'
    catalog = json.loads(catalog_path.read_text(encoding='utf-8'))
    item = next(r for r in catalog['resources'] if r['id'] == 'rife49')
    item['sha256'] = '0'*64
    atomic_json(catalog_path, catalog)
    folder = center.root/'outputs/web'
    folder.mkdir(parents=True)
    source = folder/'clip.mp4'
    source.write_bytes(b'original')
    render, release = Mock(), Mock()
    monkeypatch.setattr('app.moody_video.run', render)
    monkeypatch.setattr('app.upscale_task.release_local_models_for_auxiliary', release)
    with pytest.raises(ValueError, match='SHA-256'):
        upscale_saved_video(source.name, root=center.root, settings={'engine': 'moody_fps'})
    render.assert_not_called()
    release.assert_not_called()
    assert list(folder.iterdir()) == [source] and source.read_bytes() == b'original'
    item['sha256'] = hashlib.sha256(payload).hexdigest()
    atomic_json(catalog_path, catalog)
    messages = []
    prepare_upscale_resources(center.root, {'engine': 'moody_fps'}, lambda p, m: messages.append(m))
    assert center.resources()['rife49']['ready'] and requests == ['/rife49', '/rife49']
    assert '超分资源已就绪' in messages[-1]


def test_cancel_or_unknown_source_does_not_start_partial_downloads(resources):
    center, _, requests = resources
    with pytest.raises(InterruptedError):
        prepare_upscale_resources(center.root, {'engine': 'moody_fps'}, canceled=lambda: True)
    center.change(lambda data: data['resources'].update({'seed-vae': {'blocked': True}}))
    with pytest.raises(ValueError, match='已核实的下载来源'):
        prepare_upscale_resources(center.root, {'engine': 'seedvr2'})
    assert not requests and not list(center.runtime.glob('*.json'))


@pytest.mark.parametrize('engine,module', [('moody_fps', 'app.moody_video'), ('seedvr2', 'app.seedvr_video')])
def test_clone_worker_also_prepares_before_inference(resources, monkeypatch, engine, module):
    from app.clone_worker import upscale
    center, _, _ = resources
    monkeypatch.setattr('app.clone_worker.ROOT', center.root)
    calls = []
    settings = {'engine': engine}

    def prepare(root, selected, *, emit):
        assert root == center.root and selected == settings
        calls.append('prepared')

    def run(*args, **kwargs):
        assert calls == ['prepared']
        return 'completed'

    monkeypatch.setattr('app.workflow_preparation.prepare_upscale_resources', prepare)
    monkeypatch.setattr(module+'.run', run)
    assert upscale({'source': 'source.mp4', 'output': 'target.mp4', 'upscale_settings': settings}) == 'completed'


@pytest.mark.parametrize('engine', ['realesrgan', 'vosr2', 'topaz'])
def test_other_engines_keep_existing_preparation(tmp_path, monkeypatch, engine):
    monkeypatch.setattr(Center, 'resources', Mock(side_effect=AssertionError('无需访问其他超分资源')))
    prepare_upscale_resources(tmp_path, {'engine': engine})
