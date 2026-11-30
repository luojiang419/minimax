"""新用户按需补齐、完整性恢复与模型自动代理，不调用 GPU。"""
import copy
import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZipFile

import pytest
import requests

from app import workflow_dependencies as deps
from app.external_models import atomic_json
from app.model_download_network import configure_session
from app.workflow_center import Center, download_worker, read


@pytest.fixture
def bundle(tmp_path):
    files = {name: b'fixture-source' for name in (
        'custom_nodes/rgthree-comfy/__init__.py', 'custom_nodes/ComfyUI_UltimateSDUpscale/__init__.py',
        'custom_nodes/ComfyUI-Florence2/__init__.py', 'python_packages/diffusers/__init__.py')}
    archive = tmp_path / 'fixture.zip'
    with ZipFile(archive, 'w') as output:
        for name, content in files.items():
            output.writestr(name, content)
    manifest = {'schema': 1, 'feature': 'workflow', 'version': 'fixture-1', 'python': '3.12',
        'platform': 'win_amd64', 'base_dependency_version': 'core-1', 'archive': {
            'urls': ['https://modelscope.cn/models/owner/model/resolve/master/h3-deps/fixture-1/workflow.zip'],
            'size': archive.stat().st_size, 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
            'files': {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}}}
    atomic_json(tmp_path / deps.MANIFEST, manifest)
    return tmp_path, archive, manifest


def test_clean_install_reuses_verified_files_and_repairs_corruption(bundle, monkeypatch):
    root, archive, manifest = bundle
    downloads = []
    def downloaded(*args):
        downloads.append(args)
        return archive
    monkeypatch.setattr(deps, 'download_verified', downloaded)
    target = deps.prepare(root)
    assert deps.valid_tree(target, manifest)
    deps.prepare(root)
    assert len(downloads) == 1
    broken = target / 'custom_nodes/rgthree-comfy/__init__.py'
    broken.write_bytes(b'corrupt-source')
    assert not deps.valid_tree(target, manifest)
    deps.prepare(root)
    assert len(downloads) == 2 and deps.valid_tree(target, manifest)


def test_bad_archive_does_not_apply_partial_environment(bundle, monkeypatch):
    root, archive, manifest = bundle
    with ZipFile(archive, 'w') as output:
        for name in manifest['archive']['files']:
            output.writestr(name, b'wrong')
    monkeypatch.setattr(deps, 'download_verified', lambda *_args: archive)
    with pytest.raises(ValueError, match='解压校验失败'):
        deps.prepare(root)
    assert not deps.destination(root).exists()


@pytest.mark.parametrize('change', ['path', 'source', 'snapshot'])
def test_invalid_dependency_snapshot_is_rejected(bundle, change):
    _, _, manifest = bundle
    value = copy.deepcopy(manifest)
    if change == 'path':
        value['archive']['files']['python_packages/../../secret'] = '0'*64
    elif change == 'source':
        value['archive']['urls'] = ['https://example.com/deps.zip']
    else:
        del value['archive']['files']['python_packages/diffusers/__init__.py']
    with pytest.raises(ValueError):
        deps.validate_manifest(value)


def test_builder_preserves_portable_configs_and_excludes_models_and_obsolete_metadata(bundle, tmp_path):
    from scripts.build_h3_dependencies import build_workflow
    root, _, manifest = bundle
    source = root/'source'
    for name in manifest['archive']['files']:
        path = source/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("__version__ = '0.35.2'" if 'diffusers' in name else '# fixture', encoding='utf-8')
    config = source/'custom_nodes/ComfyUI-Frame-Interpolation/config.yaml'
    config.parent.mkdir(parents=True)
    config.write_text('ckpts_path: F:/private/models\nops_backend: taichi\n', encoding='utf-8')
    for name in ['python_packages/diffusers-0.42.1.dist-info/METADATA', 'python_packages/torch/__init__.py',
                 'custom_nodes/example/model.safetensors']:
        path = source/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'not part of payload')
    build_workflow(root/'output', root/'result.json', 'test-build-1', 'owner/model', source)
    with ZipFile(root/'output/workflow-extensions-win-py312.zip') as archive:
        assert not any('torch/' in name or '0.42.1' in name or name.endswith('.safetensors') for name in archive.namelist())
        assert b'F:/private' not in archive.read('custom_nodes/ComfyUI-Frame-Interpolation/config.yaml')
        assert b'[default]' in archive.read('custom_nodes/ComfyUI-Impact-Pack/impact-pack.ini')


def test_default_uses_qwen_without_downloading_optional_workflows(bundle, monkeypatch):
    root, _, _ = bundle
    atomic_json(root/'scripts/workflow-model-catalog.json', {'resources': [], 'presets': [
        {'id': 'optional', 'name': 'Optional Krea', 'family': 'Krea2', 'type': '图片',
         'recipe': 'krea', 'supported': True, 'steps': 8, 'cfg': 1}]})
    center = Center(root, model_root=root/'models')
    started = []
    monkeypatch.setattr(center, 'start', lambda id: started.append(id))
    assert center.resolve(None, '图片') is None and not started
    workflow = center.workflows()[0]
    assert workflow['missing'] == ['workflow-runtime'] and not workflow['ready']
    center.command({'action': 'replenish', 'id': 'optional'})
    assert started == ['workflow-runtime']
    assert center.load()['defaults']['图片'] == ''


def test_runtime_pause_survives_progress_updates(bundle, monkeypatch):
    root, _, _ = bundle
    center = Center(root, model_root=root/'models')
    center.start('workflow-runtime', spawn=False)
    def prepare(_root, emit, canceled):
        taskfile = center.task('workflow-runtime')
        atomic_json(taskfile, {**read(taskfile, {}), 'pause_requested': True})
        emit(50, '正在下载')
        assert canceled()
        raise InterruptedError()
    monkeypatch.setattr(deps, 'prepare', prepare)
    download_worker(center, 'workflow-runtime')
    assert read(center.task('workflow-runtime'), {})['state'] == 'paused'


@pytest.mark.parametrize('url,mode,expected', [
    ('https://modelscope.cn/models/a', 'auto', 'direct'),
    ('https://huggingface.co/a', 'auto', 'proxy'),
    ('https://civitai.com/api/download/models/1', 'auto', 'proxy'),
    ('https://huggingface.co/a', 'direct', 'direct'),
    ('http://127.0.0.1:1234/a', 'proxy', 'direct')])
def test_auto_proxy_uses_source_and_never_proxies_localhost(monkeypatch, url, mode, expected):
    import app.model_download_network as network
    monkeypatch.setattr(network, 'getproxies', lambda: {'https': 'http://user-proxy:8080'})
    with requests.Session() as session:
        assert configure_session(session, {'network': mode}, url) == expected
        assert bool(session.proxies) == (expected == 'proxy')
        assert not session.trust_env


def test_model_directory_download_resume_and_hash_failure(tmp_path):
    payloads = {'config.json': b'{"model":"fixture"}', 'model.safetensors': b'complete-weight-bytes'}
    offsets = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass
        def do_GET(self):
            data = payloads[self.path.lstrip('/')]
            start = int(self.headers.get('Range', 'bytes=0-').split('=')[1].split('-')[0])
            offsets.append((self.path, start))
            self.send_response(206 if start else 200)
            self.send_header('Content-Length', str(len(data)-start))
            if start:
                self.send_header('Content-Range', f'bytes {start}-{len(data)-1}/{len(data)}')
            self.end_headers()
            self.wfile.write(data[start:])
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        item = {'id': 'directory', 'name': 'Directory', 'kind': 'directory', 'filename': 'Florence',
            'category': '自动描述模型', 'category_dir': 'LLM', 'required_files': list(payloads),
            'bytes': sum(map(len, payloads.values())), 'files': {name: {'size': len(data),
                'sha256': hashlib.sha256(data).hexdigest(), 'urls': [f'http://127.0.0.1:{server.server_port}/{name}']}
                for name, data in payloads.items()}}
        atomic_json(tmp_path/'scripts/workflow-model-catalog.json', {'resources': [item], 'presets': []})
        center = Center(tmp_path, model_root=tmp_path/'models')
        center.start('directory', spawn=False)
        target = Path(read(center.task('directory'), {})['target'])
        target.mkdir(parents=True)
        (target/'model.safetensors.part').write_bytes(payloads['model.safetensors'][:5])
        download_worker(center, 'directory')
        assert read(center.task('directory'), {})['state'] == 'completed'
        assert center.resources()['directory']['ready']
        assert ('/model.safetensors', 5) in offsets
        assert all((target/name).read_bytes() == data for name, data in payloads.items())
        unrelated = target/'user-notes.txt'
        unrelated.write_text('keep', encoding='utf-8')
        center.remove('directory', confirmed=True)
        assert unrelated.read_text(encoding='utf-8') == 'keep'
        item['files']['model.safetensors']['sha256'] = '0'*64
        atomic_json(tmp_path/'scripts/workflow-model-catalog.json', {'resources': [item], 'presets': []})
        center.start('directory', spawn=False)
        download_worker(center, 'directory')
        assert read(center.task('directory'), {})['state'] == 'failed'
        assert not (target/'model.safetensors').exists()
        assert not center.resources()['directory']['ready']
    finally:
        server.shutdown()
        server.server_close()
