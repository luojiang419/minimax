"""魔塔创作资源的缺失恢复、损坏拒绝、免联网复用与真实 HTTP 接入。"""
import copy
import hashlib
import io
import json
from pathlib import Path
from unittest.mock import Mock
import zipfile

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
import pytest

from app import creative_resources as resources

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def environment(tmp_path, monkeypatch):
    data = json.loads((ROOT / resources.MANIFEST).read_text(encoding='utf-8'))
    archives = {}
    for name, spec in data['resources'].items():
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, 'w') as archive:
            for filename in spec['files']:
                content = ('test ' + filename + ('\n' if filename in {'LICENSE', 'NOTICE'} else '')).encode()
                archive.writestr(filename, content)
                spec['files'][filename] = hashlib.sha256(content).hexdigest()
        archives[name] = payload.getvalue()
        spec['size'] = len(archives[name])
        spec['sha256'] = hashlib.sha256(archives[name]).hexdigest()
    path = tmp_path / resources.MANIFEST
    path.parent.mkdir()
    path.write_text(json.dumps(data))
    web = tmp_path / 'web'
    web.mkdir()
    calls = []

    class Response(io.BytesIO):
        status = 200
        headers = {}

    def download(request, **kwargs):
        calls.append(request.full_url)
        name = 'sam' if request.full_url.endswith('atlas-sam-vit-base.zip') else 'web'
        return Response(archives[name])

    monkeypatch.setattr('urllib.request.urlopen', download)
    monkeypatch.setattr('huggingface_hub.try_to_load_from_cache', lambda **_: None)
    return tmp_path, web, data, calls, archives


def test_first_sam_download_and_offline_reuse(environment, monkeypatch):
    root, _, data, calls, _ = environment
    with pytest.raises(FileNotFoundError):
        resources.sam_path(root)
    target = resources.sam_path(root, download=True)
    assert resources.valid_tree(target, data['resources']['sam'])
    assert len(calls) == 1 and 'modelscope.cn' in calls[0]
    monkeypatch.setattr('urllib.request.urlopen', Mock(side_effect=AssertionError('must be offline')))
    assert resources.sam_path(root, download=True) == target
    assert resources.sam_path(root) == target


def test_same_size_corrupt_model_repaired_from_verified_cache(environment):
    root, _, data, calls, _ = environment
    target = resources.sam_path(root, download=True)
    model = target / 'model.safetensors'
    model.write_bytes(b'x' * model.stat().st_size)
    with pytest.raises(FileNotFoundError):
        resources.sam_path(root)
    resources.sam_path(root, download=True)
    assert resources.valid_tree(target, data['resources']['sam'])
    assert len(calls) == 1  # 复用校验过的 ZIP，不再联网


def test_corrupt_download_does_not_install_partial_resources(environment):
    root, web, data, calls, archives = environment
    archives['web'] = b'invalid archive'
    with pytest.raises(RuntimeError):
        resources.prepare_web(root, web)
    assert list(web.iterdir()) == []


def test_bad_member_hash_prevents_any_install(environment):
    root, web, data, _, _ = environment
    data['resources']['web']['files']['ai-set/three.js'] = '0' * 64
    (root / resources.MANIFEST).write_text(json.dumps(data))
    with pytest.raises(ValueError, match='逐文件校验失败'):
        resources.prepare_web(root, web)
    assert list(web.iterdir()) == []


@pytest.mark.parametrize('prefix', ['/assets/', '/assets/releases/0123456789abcdefabcd/', '/'])
def test_request_repairs_web_and_preserves_personal_assets(environment, prefix):
    root, web, data, calls, _ = environment
    personal = root / 'data/ai-set/assets/private.glb'
    personal.parent.mkdir(parents=True)
    personal.write_bytes(b'user model')
    app = FastAPI()
    resources.install_web_recovery(app, root, web)
    resources.install_web_recovery(app, root, web)  # 片场/编辑器共用一次
    app.mount(prefix.rstrip('/') or '/', StaticFiles(directory=web, html=True))
    with TestClient(app) as client:
        assert client.get(prefix + 'ai-set/index.html').status_code == 200
        assert client.get(prefix + 'image-studio/atlas/mask-editor.js').status_code == 200
        assert client.get(prefix + 'ai-set/missing.js').status_code == 404
        broken = web / 'ai-set/three.js'
        broken.write_bytes(b'broken')
        response = client.get(prefix + 'ai-set/three.js')
        assert response.status_code == 200 and response.content == b'test ai-set/three.js'
    assert resources.valid_tree(web, data['resources']['web'])
    assert len(calls) == 1 and personal.read_bytes() == b'user model'


@pytest.mark.parametrize('mutation', ['path', 'url', 'snapshot'])
def test_rejects_unsafe_or_incomplete_manifest(environment, mutation):
    root, _, data, _, _ = environment
    data = copy.deepcopy(data)
    spec = data['resources']['web']
    if mutation == 'path':
        spec['files']['../data/projects.sqlite3'] = '0' * 64
    elif mutation == 'url':
        spec['urls'] = ['https://huggingface.co/arbitrary/file.zip']
    else:
        del spec['files']['ai-set/program-runtime.wasm']
    (root / resources.MANIFEST).write_text(json.dumps(data))
    with pytest.raises(ValueError):
        resources.load_manifest(root)


def test_partial_hf_cache_reused_without_hf_network(environment, monkeypatch):
    root, _, data, calls, _ = environment
    cache = root / 'hf-cache'
    cache.mkdir()
    (cache / 'model.safetensors').write_bytes(b'test model.safetensors')
    monkeypatch.setattr('huggingface_hub.try_to_load_from_cache', lambda **kw: str(cache / kw['filename']) if kw['filename'] == 'model.safetensors' else None)
    copied = []
    original = resources.shutil.copyfile

    def track(source, destination):
        copied.append(Path(source))
        return original(source, destination)

    monkeypatch.setattr(resources.shutil, 'copyfile', track)
    target = resources.sam_path(root, download=True)
    assert cache / 'model.safetensors' in copied
    assert resources.valid_tree(target, data['resources']['sam'])
    assert len(calls) == 1


def test_different_resource_bytes_fail_hash_check(tmp_path):
    digest = hashlib.sha256(b'code\nline\n').hexdigest()
    text = tmp_path / 'index.html'
    text.write_bytes(b'code\r\nline\r\n')
    assert not resources.matches(text, digest)
    wasm = tmp_path / 'program-runtime.wasm'
    wasm.write_bytes(b'code\r\nline\r\n')
    assert not resources.matches(wasm, digest)


def test_explicit_web_text_normalization_preserves_windows_checkout(tmp_path):
    digest = hashlib.sha256(b'code\nline\n').hexdigest()
    text = tmp_path / 'index.html'
    text.write_bytes(b'code\r\nline\r\n')
    assert resources.matches(text, digest, text_newlines=True)
    assert not resources.matches(text, digest)  # 文本容差不能污染二进制校验缓存


def test_cpu_assistant_runtime_prefers_modelscope():
    from app.local_assistant_models import ASSETS, download_urls
    urls = download_urls(ASSETS['llama-runtime'])
    assert urls[0].startswith('https://modelscope.cn/models/jiangjiang419/minimaxh3/')
    assert 'b12559-win-cpu-x64-1' in urls[0]


def test_original_mask_progress_callback_works_during_download(environment, monkeypatch):
    root, _, _, calls, _ = environment
    from app.atlas_upstream import local_masks
    monkeypatch.setattr('app.config.ROOT_DIR', root)
    monkeypatch.setattr(local_masks, '_runtime', lambda **_: None)
    monkeypatch.delenv('ATLAS_SAM_MODEL', raising=False)
    phases = []
    path = local_masks.model_path(download=True, progress=phases.append)
    assert (path / 'model.safetensors').is_file()
    assert phases and set(phases) <= {'preparing_component', 'loading_model'}
    assert len(calls) == 1


def test_new_manifest_reuses_older_local_sam_without_network(environment, monkeypatch):
    root, _, data, calls, _ = environment
    target = resources.sam_path(root, download=True)
    original_version = data['resources']['sam']['version']
    data['resources']['web']['version'] = data['version']
    data['version'] = '20261126-creative-tools-3'
    (root / resources.MANIFEST).write_text(json.dumps(data))
    monkeypatch.setattr('urllib.request.urlopen', Mock(side_effect=AssertionError('installed model must be reused')))
    assert resources.sam_path(root, download=True) == target
    assert target.name == original_version
    assert len(calls) == 1


def test_packaged_windows_licenses_and_existing_hf_model_need_no_download(environment, monkeypatch):
    root, _, data, calls, _ = environment
    cache = root / 'existing-model'
    cache.mkdir()
    for name in ('config.json', 'model.safetensors', 'preprocessor_config.json'):
        (cache / name).write_bytes(('test ' + name).encode())
    licenses = root / 'third_party/sam'
    licenses.mkdir(parents=True)
    for name in ('LICENSE', 'NOTICE'):
        (licenses / name).write_bytes(('test ' + name + '\r\n').encode())
    monkeypatch.setattr('huggingface_hub.try_to_load_from_cache', lambda **kw: str(cache / kw['filename']))
    monkeypatch.setattr('urllib.request.urlopen', Mock(side_effect=AssertionError('must reuse complete local weights')))
    target = resources.sam_path(root, download=True)
    assert resources.valid_tree(target, data['resources']['sam'])
    assert calls == []
