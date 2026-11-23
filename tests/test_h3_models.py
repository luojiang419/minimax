"""H3 按需模型选择、真实 HTTP 续传、执行顺序和发布门禁。"""
import copy
import hashlib
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import comfy_client, h3_models
from app.h3_workflow import build_prompt, sanitize_request

ROOT = Path(__file__).resolve().parents[1]


def graph(acceleration='standard', **request):
    return build_prompt(sanitize_request({'prompt': 'A sailboat on the sea.', 'duration': 1,
                                         'seed': 42, **request}), acceleration_mode=acceleration, nsfw_enabled=False)


@pytest.fixture
def models(tmp_path, monkeypatch):
    manifest = h3_models.load_manifest(ROOT)
    blobs = {}
    for name, spec in manifest['models'].items():
        blobs[name] = (name.encode() + b'\0') * 64
        spec.update(size=len(blobs[name]), sha256=hashlib.sha256(blobs[name]).hexdigest())
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    (scripts / 'h3-models.json').write_text(json.dumps(manifest), encoding='utf-8')
    comfy = tmp_path / 'vendor/ComfyUI'
    state = {'requests': [], 'ignore_range': False, 'bad_range': False, 'corrupt': False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            name = self.path.lstrip('/')
            data = blobs[name]
            header = self.headers.get('Range')
            state['requests'].append((name, header))
            offset = int(header.split('=')[1].split('-')[0]) if header and not state['ignore_range'] else 0
            self.send_response(206 if header and not state['ignore_range'] else 200)
            if header and not state['ignore_range']:
                self.send_header('Content-Range', f"bytes {0 if state['bad_range'] else offset}-{len(data)-1}/{len(data)}")
            data = (b'x' * len(data) if state['corrupt'] else data)[offset:]
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original_open = urllib.request.urlopen

    def local_open(request, timeout):
        # 清单仍验证固定魔塔 URL；网络流量定向到隔离 HTTP 服务。
        name = request.full_url.split('/resolve/', 1)[1].split('/', 1)[1]
        local = urllib.request.Request(f'http://127.0.0.1:{server.server_port}/{name}', headers=dict(request.headers))
        return original_open(local, timeout=timeout)

    monkeypatch.setattr('app.clone_depth_runtime.urllib.request.urlopen', local_open)
    yield tmp_path, comfy, manifest, blobs, state
    server.shutdown()
    server.server_close()
    thread.join()


def test_selects_only_actual_standard_turbo_reference_and_vsa_models():
    manifest = h3_models.load_manifest(ROOT)
    standard = h3_models.required_models(graph(), manifest)
    assert len(standard) == 4
    assert not any('ref2va' in name or 'turbo' in name for name in standard)
    turbo = h3_models.required_models(graph('turbo_8step'), manifest)
    assert len(turbo) == 5 and any('turbo' in name for name in turbo)
    reference = h3_models.required_models(graph(mode='references', reference_images=['a.png']), manifest)
    assert len(reference) == 4
    assert any('ref2va' in name for name in reference)
    assert not any('fl2va' in name for name in reference)
    vsa = h3_models.required_models(graph('vsa_4step'), manifest)
    assert len(vsa) == 3 and not any('diffusion_models' in name for name in vsa)


@pytest.mark.parametrize('damage', ['missing', 'hash', 'size', 'url', 'revision', 'traversal'])
def test_manifest_rejects_incomplete_or_untrusted_catalog(tmp_path, damage):
    manifest = copy.deepcopy(h3_models.load_manifest(ROOT))
    name = min(manifest['models'])
    if damage == 'missing':
        manifest['models'].pop(name)
    elif damage == 'traversal':
        manifest['models']['../outside'] = manifest['models'].pop(name)
    elif damage == 'hash':
        manifest['models'][name]['sha256'] = 'bad'
    elif damage == 'size':
        manifest['models'][name]['size'] = -1
    else:
        manifest['models'][name]['urls'] = ['https://evil.invalid/model' if damage == 'url'
                                          else f'https://modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/master/{name}']
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts/h3-models.json').write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(ValueError):
        h3_models.load_manifest(tmp_path)


def test_missing_downloads_then_reuses_without_network_or_rehash(models, monkeypatch):
    root, comfy, manifest, blobs, state = models
    progress = []
    assert h3_models.prepare_models(root, comfy, graph(), lambda *args: progress.append(args))
    expected = h3_models.required_models(graph(), manifest)
    assert {name for name, _ in state['requests']} == set(expected)
    for name in expected:
        assert (comfy / 'models' / name).read_bytes() == blobs[name]
    assert progress[-1] == (100, 'H3 基础模型已齐全，正在继续生成')
    state['requests'].clear()
    monkeypatch.setattr('app.clone_depth_runtime.hashlib.sha256', Mock(side_effect=AssertionError('重复哈希')))
    assert not h3_models.prepare_models(root, comfy, graph())
    assert state['requests'] == []


@pytest.mark.parametrize('ignore_range', [False, True])
def test_partial_download_resumes_or_restarts_when_range_ignored(models, ignore_range):
    root, comfy, manifest, blobs, state = models
    prompt = graph()
    name = h3_models.required_models(prompt, manifest)[0]
    target = comfy / 'models' / name
    target.parent.mkdir(parents=True)
    target.with_name(target.name + '.part').write_bytes(blobs[name][:127])
    state['ignore_range'] = ignore_range
    h3_models.prepare_models(root, comfy, prompt)
    assert state['requests'][0] == (name, 'bytes=127-')
    assert target.read_bytes() == blobs[name]


def test_wrong_range_preserves_original_and_does_not_mark_verified(models):
    root, comfy, manifest, blobs, state = models
    name = h3_models.required_models(graph(), manifest)[0]
    target = comfy / 'models' / name
    target.parent.mkdir(parents=True)
    target.write_bytes(b'old-model')
    part = target.with_name(target.name + '.part')
    part.write_bytes(blobs[name][:127])
    state['bad_range'] = True
    with pytest.raises(RuntimeError, match='断点响应'):
        h3_models.prepare_models(root, comfy, graph())
    assert target.read_bytes() == b'old-model'
    assert part.read_bytes() == blobs[name][:127]
    assert not (root / 'outputs/runtime/h3-models-verified.json').exists()


def test_existing_model_is_reused_by_size_and_bad_download_preserves_old_file(models):
    root, comfy, manifest, blobs, state = models
    prompt = graph()
    h3_models.prepare_models(root, comfy, prompt)
    name = h3_models.required_models(prompt, manifest)[0]
    target = comfy / 'models' / name
    target.write_bytes(b'x' * len(blobs[name]))
    state['requests'].clear()
    assert not h3_models.prepare_models(root, comfy, prompt)
    assert not state['requests']
    target.write_bytes(b'old-model')
    state['corrupt'] = True
    with pytest.raises(RuntimeError, match='校验失败'):
        h3_models.prepare_models(root, comfy, prompt)
    assert target.read_bytes() == b'old-model'
    state['corrupt'] = False
    h3_models.prepare_models(root, comfy, prompt)
    assert target.read_bytes() == blobs[name]


def test_cancel_preserves_partial_and_next_attempt_continues(models):
    root, comfy, manifest, blobs, state = models
    name = h3_models.required_models(graph(), manifest)[0]
    target = comfy / 'models' / name
    canceled = False

    def progress(_percent, message):
        nonlocal canceled
        if '魔搭下载' in message:
            canceled = True

    with pytest.raises(InterruptedError):
        h3_models.prepare_models(root, comfy, graph(), progress, lambda: canceled)
    assert not target.exists()
    assert target.with_name(target.name + '.part').is_file()
    h3_models.prepare_models(root, comfy, graph())
    assert target.read_bytes() == blobs[name]
    assert sum(request[0] == name for request in state['requests']) == 1


def test_cancellation_while_waiting_for_another_preparation(models):
    from app.process_lock import InterProcessLock
    root, comfy, *_ = models
    canceled = False

    def progress(*_):
        nonlocal canceled
        canceled = True

    with InterProcessLock(root / 'outputs/runtime/h3-models.lock', 1), pytest.raises(InterruptedError):
        h3_models.prepare_models(root, comfy, graph(), progress, lambda: canceled)


def test_concurrent_preparation_downloads_each_file_once(models):
    from concurrent.futures import ThreadPoolExecutor
    root, comfy, manifest, _, state = models
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: h3_models.prepare_models(root, comfy, graph()), range(2)))
    assert sorted(results) == [False, True]
    assert len(state['requests']) == len(h3_models.required_models(graph(), manifest))


def test_partial_external_override_downloads_only_remaining_defaults(models):
    root, comfy, _manifest, _blobs, state = models
    prompt = graph()
    prompt['6']['inputs']['unet_name'] = 'external/abc/custom.safetensors'
    h3_models.prepare_models(root, comfy, prompt)
    assert len(state['requests']) == 3
    assert not any(name.startswith('diffusion_models/') for name, _ in state['requests'])


def test_low_disk_space_does_not_start_download(models, monkeypatch):
    root, comfy, _, _, state = models
    monkeypatch.setattr(h3_models.shutil, 'disk_usage', lambda _: type('Usage', (), {'free': 0})())
    with pytest.raises(RuntimeError, match='磁盘空间不足'):
        h3_models.prepare_models(root, comfy, graph())
    assert not state['requests']


@pytest.mark.parametrize('host,directory', [('example.com', 'vendor/ComfyUI'), ('127.0.0.1', 'custom-comfy')])
def test_remote_and_custom_backends_are_untouched(tmp_path, monkeypatch, host, directory):
    monkeypatch.setattr(comfy_client, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(comfy_client, 'COMFY_DIR', tmp_path / directory)
    monkeypatch.setattr(comfy_client, 'COMFY_HOST', host)
    prepare = Mock(side_effect=AssertionError('不应修改模型'))
    monkeypatch.setattr(h3_models, 'prepare_models', prepare)
    client = comfy_client.ComfyClient()
    try:
        client.prepare_h3_models(graph())
        prepare.assert_not_called()
    finally:
        client._startup_executor.shutdown()


def test_preparation_completes_then_submits_original_graph(models, monkeypatch):
    root, comfy, manifest, blobs, _state = models
    monkeypatch.setattr(comfy_client, 'ROOT_DIR', root)
    monkeypatch.setattr(comfy_client, 'COMFY_DIR', comfy)
    monkeypatch.setattr(comfy_client, 'COMFY_HOST', '127.0.0.1')
    client = comfy_client.ComfyClient()
    prompt = graph()
    original = copy.deepcopy(prompt)
    client.ensure_running = Mock()
    client._ensure_generation_budget = Mock()
    client.check_h3_nodes = Mock(return_value={'ok': True})
    client._get_json = Mock(return_value={'task': {'status': {'status_str': 'success'}}})
    client._copy_latest_video = Mock(return_value=Path('finished.mp4'))
    client._node_info_cache = {'old': {}}

    def submit(_path, payload):
        for name in h3_models.required_models(prompt, manifest):
            assert (comfy / 'models' / name).read_bytes() == blobs[name]
        assert json.loads(payload)['prompt'] == original
        assert client._node_info_cache is None
        return {'prompt_id': 'task'}

    client._post_json = Mock(side_effect=submit)
    progress = []
    try:
        assert client.run_prompt(prompt, external_models={}, on_model_preparation=lambda *args: progress.append(args)) == Path('finished.mp4')
        client._post_json.assert_called_once()
        assert progress[-1][0] == 100 and prompt == original
    finally:
        client._startup_executor.shutdown()


def test_external_override_is_mapped_before_download_and_submitted(models, monkeypatch):
    root, comfy, _, _, state = models
    monkeypatch.setattr(comfy_client, 'ROOT_DIR', root)
    monkeypatch.setattr(comfy_client, 'COMFY_DIR', comfy)
    monkeypatch.setattr(comfy_client, 'COMFY_HOST', '127.0.0.1')
    alternate = root / 'external.safetensors'
    alternate.write_bytes(b'user model')
    external = {'path': '', 'components': {'model': str(alternate)}, 'loras': []}
    client = comfy_client.ComfyClient()
    client.ensure_running = Mock()
    client.prepare_external_backend = Mock()
    client._ensure_generation_budget = Mock()
    client.check_h3_nodes = Mock(return_value={'ok': True})
    client._post_json = Mock(side_effect=RuntimeError('captured'))
    try:
        with pytest.raises(RuntimeError, match='captured'):
            client.run_prompt(graph(), external_models=external)
        submitted = json.loads(client._post_json.call_args.args[1])['prompt']
        assert submitted['6']['inputs']['unet_name'].startswith('external/')
        assert not any(name.startswith('diffusion_models/') for name, _ in state['requests'])
        assert len(state['requests']) == 3
        alternate.unlink()
        state['requests'].clear()
        with pytest.raises(ValueError, match='未发现模型组件'):
            client.run_prompt(graph(), external_models=external)
        assert not state['requests']
    finally:
        client._startup_executor.shutdown()


@pytest.mark.parametrize('failure', ['corrupt', 'cancel'])
def test_preparation_failure_or_cancel_never_starts_backend_or_submits(models, monkeypatch, failure):
    root, comfy, _, _, state = models
    monkeypatch.setattr(comfy_client, 'ROOT_DIR', root)
    monkeypatch.setattr(comfy_client, 'COMFY_DIR', comfy)
    monkeypatch.setattr(comfy_client, 'COMFY_HOST', '127.0.0.1')
    state['corrupt'] = True
    client = comfy_client.ComfyClient()
    client.ensure_running = Mock()
    client._post_json = Mock()
    try:
        with pytest.raises(InterruptedError if failure == 'cancel' else RuntimeError):
            client.run_prompt(graph(), external_models={}, canceled=lambda: failure == 'cancel')
        client.ensure_running.assert_not_called()
        client._post_json.assert_not_called()
    finally:
        client._startup_executor.shutdown()
