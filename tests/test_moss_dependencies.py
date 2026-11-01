"""独立 MOSS 快照的完整性、损坏修复和输出选择；不执行 GPU 推理。"""
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from app import moss_dependencies as deps
from app.seedvr_video import output_video


def fixture_snapshot(root):
    names = ['backend/main.py', 'backend/comfy/text_encoders/moss_image.py',
             'python_packages/comfy_kitchen/__init__.py',
             'custom_nodes/ComfyUI-SeedVR2_VideoUpscaler/src/interfaces/video_upscaler.py']
    files = {name: ('fixture '+name).encode() for name in names}
    version = 'fixture-moss-1'
    archive = root/'outputs/runtime/moss-downloads'/version/'moss-runtime-win-py312.zip'
    archive.parent.mkdir(parents=True)
    with zipfile.ZipFile(archive, 'w') as output:
        for name, raw in files.items():
            output.writestr(name, raw)
    manifest = {'schema': 1, 'feature': 'moss', 'version': version, 'python': '3.12', 'platform': 'win_amd64',
                'backend_commit': 'fixture', 'archive': {'name': archive.name, 'size': archive.stat().st_size,
                'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
                'urls': [f'https://modelscope.cn/models/fixture/model/resolve/master/h3-deps/{version}/{archive.name}'],
                'files': {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}}}
    path = root/deps.MANIFEST
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(manifest), encoding='utf-8')
    return manifest, files


def test_installs_from_verified_cache_and_repairs_same_size_corruption(tmp_path):
    manifest, files = fixture_snapshot(tmp_path)
    target = deps.prepare(tmp_path)
    assert deps.valid(target, manifest)
    source = target/'backend/main.py'
    source.write_bytes(b'x'*source.stat().st_size)
    assert not deps.valid(target, manifest)
    deps.prepare(tmp_path)
    assert source.read_bytes() == files['backend/main.py']


@pytest.mark.parametrize('path', ['python_packages/torch/new.py', 'backend/../escape.py', 'custom_nodes/node/weights.safetensors', 'backend/.env'])
def test_rejects_forbidden_dependency_payload(tmp_path, path):
    manifest, _ = fixture_snapshot(tmp_path)
    manifest['archive']['files'][path] = '0'*64
    (tmp_path/deps.MANIFEST).write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(ValueError):
        deps.load(tmp_path)


def test_seedvr_output_does_not_select_input_preview(tmp_path):
    folder = tmp_path/'SeedVR2'
    folder.mkdir()
    final = folder/'upscaled.mp4'
    final.write_bytes(b'output fixture')
    history = {'outputs': {'1': {'images': [{'filename': 'source.mp4', 'type': 'input'}]},
                           '7': {'images': [{'filename': 'upscaled.mp4', 'subfolder': 'SeedVR2', 'type': 'output'}]}}}
    assert output_video(history, tmp_path) == final.resolve()
    history['outputs']['7']['images'][0]['subfolder'] = '..'
    with pytest.raises(ValueError):
        output_video(history, tmp_path)


def test_runtime_upgrade_keeps_user_models_port_and_python(tmp_path, monkeypatch):
    from app import moss_runtime
    fixture_snapshot(tmp_path)
    backend = tmp_path/'new-backend'
    (backend/'comfy/text_encoders').mkdir(parents=True)
    (backend/'comfy/text_encoders/moss_image.py').write_text('')
    packages = tmp_path/'packages'; packages.mkdir()
    models = tmp_path/'user-models'; models.mkdir()
    python = tmp_path/'python.exe'; python.write_text('')
    previous = {'schema': 1, 'version': 'old', 'port': 18501, 'models': str(models), 'python': str(python)}
    config = tmp_path/'config/moss-runtime.json'; config.parent.mkdir()
    config.write_text(json.dumps(previous), encoding='utf-8')
    monkeypatch.setattr(deps, 'default_profile', lambda root: {**previous, 'version': 'fixture-moss-1',
        'backend': str(backend), 'python_packages': str(packages)})
    result = moss_runtime.profile(tmp_path)
    assert result['version'] == 'fixture-moss-1' and result['backend'] == str(backend)
    assert all(result[key] == previous[key] for key in ('models', 'port', 'python'))
    assert json.loads(config.read_text(encoding='utf-8')) == result
