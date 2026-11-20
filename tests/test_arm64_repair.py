"""验证架构隔离、真实文件损坏、离线恢复事务及拒绝误覆盖。"""
import hashlib
import json
import os
import struct
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import arm64_runtime as native
from app import comfy_client, h3_dependencies
from scripts import repair_arm64 as repair


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf-8')


def pe(path, machine=0xaa64):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = bytearray(80)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 0x3c, 64)
    data[64:68] = b'PE\0\0'
    struct.pack_into('<H', data, 68, machine)
    path.write_bytes(data)


@pytest.fixture
def environment(tmp_path, monkeypatch):
    root = tmp_path / 'installed'
    directory = root / 'outputs/runtime/h3-arm64/test'
    python = directory / 'standalone-env/python.exe'
    pe(python)
    archive = directory / 'h3-arm64-support.zip'
    data = b'# verified backend\n'
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('main.py', data)
    manifest = {'version': 'test', 'critical_files': {'standalone-env/python.exe':
        {'size': python.stat().st_size, 'sha256': native.digest(python)}},
        'support': {'name': archive.name, 'size': archive.stat().st_size, 'sha256': native.digest(archive),
                    'files': {'main.py': hashlib.sha256(data).hexdigest()}}, 'runtime_files': {}}
    manifest_file = root / 'scripts/h3-arm64-dependencies.json'
    write_json(manifest_file, manifest)
    write_json(root / 'config/h3-arm64-active.json', {'version': 'test', 'manifest_sha256': native.digest(manifest_file)})
    monkeypatch.setattr(native, 'is_windows_arm64', lambda: True)
    return root, directory, manifest


def test_native_os_detection_in_x64_emulation(monkeypatch):
    monkeypatch.setattr(native.sys, 'platform', 'win32')
    monkeypatch.setenv('PROCESSOR_ARCHITECTURE', 'AMD64')
    monkeypatch.setenv('PROCESSOR_ARCHITEW6432', 'ARM64')
    assert native.is_windows_arm64()
    monkeypatch.delenv('PROCESSOR_ARCHITEW6432')
    assert not native.is_windows_arm64()


def test_corruption_and_wrong_architecture_never_fall_back(environment):
    root, directory, manifest = environment
    assert native.active(root)['python'].name == 'python.exe'
    pe(directory / 'standalone-env/python.exe', 0x8664)
    with pytest.raises(RuntimeError, match='ARM64'):
        native.active(root)


def test_same_size_corruption_is_detected(environment):
    root, directory, manifest = environment
    path = directory / 'standalone-env/python.exe'
    data = bytearray(path.read_bytes())
    data[-1] = 1
    path.write_bytes(data)
    with pytest.raises(RuntimeError, match='损坏'):
        native.active(root)


def test_offline_backend_repair_and_healthy_reuse(environment, monkeypatch):
    root, directory, manifest = environment
    comfy = root / 'vendor/ComfyUI'
    before = Mock()
    forbidden = Mock(side_effect=AssertionError('must not download x64 dependencies'))
    monkeypatch.setattr(h3_dependencies, 'download_verified', forbidden)
    from app import arm64_dependencies
    monkeypatch.setattr(arm64_dependencies, 'ensure', lambda root, emit, before_install, **kwargs:
                        native.prepare_dependencies(root, comfy, emit, before_install))
    assert h3_dependencies.prepare_h3_dependencies(root, comfy, before_install=before)
    assert (comfy / 'main.py').read_bytes() == b'# verified backend\n'
    before.assert_called_once()
    assert not h3_dependencies.prepare_h3_dependencies(root, comfy)
    forbidden.assert_not_called()


def test_bad_support_archive_does_not_modify_backend(environment):
    root, directory, manifest = environment
    comfy = root / 'vendor/ComfyUI'
    comfy.mkdir(parents=True)
    (comfy / 'main.py').write_text('preserve')
    (directory / 'h3-arm64-support.zip').write_bytes(b'corrupt')
    before = Mock()
    with pytest.raises(RuntimeError, match='修复资源'):
        native.prepare_dependencies(root, comfy, lambda *_: None, before)
    assert (comfy / 'main.py').read_text() == 'preserve'
    before.assert_not_called()


def test_native_environment_and_command_do_not_use_x64_overlay(environment, monkeypatch):
    root, directory, manifest = environment
    monkeypatch.setattr(comfy_client, 'ROOT_DIR', root)
    monkeypatch.setattr(comfy_client, 'COMFY_DIR', root / 'vendor/ComfyUI')
    monkeypatch.setattr(comfy_client, 'comfy_vram_reserve_gb', lambda: 2.0)
    monkeypatch.setenv('PYTHONPATH', 'old-x64-overlay')
    monkeypatch.setenv('PYTHONHOME', 'old-x64-python')
    monkeypatch.setenv('VIRTUAL_ENV', 'old-x64-venv')
    monkeypatch.setenv('MINIMAX_COMFY_PYTHON', 'wrong-x64.exe')
    command = comfy_client._build_comfy_command()
    assert command[0] == str(directory / 'standalone-env/python.exe')
    assert '--use-pytorch-cross-attention' in command and '--normalvram' in command
    assert '--lowvram' not in command and '--fast-disk' not in command
    assert '--disable-all-custom-nodes' in command and '--whitelist-custom-nodes' in command
    env = comfy_client._clean_network_env()
    assert not {'PYTHONHOME', 'PYTHONPATH', 'VIRTUAL_ENV'} & env.keys()
    assert env['PYTHONNOUSERSITE'] == '1'


@pytest.mark.parametrize('relative', ['../outside', 'C:/outside', '/outside'])
def test_path_escape_is_rejected(tmp_path, relative):
    with pytest.raises(ValueError):
        native.confined(tmp_path, relative)


def test_custom_backend_is_preserved(environment, tmp_path):
    root, directory, manifest = environment
    external = tmp_path / 'other-comfy'
    with pytest.raises(RuntimeError, match='自定义'):
        native.prepare_dependencies(root, external, lambda *_: None, lambda: None)
    assert not external.exists()


def test_failed_cuda_probe_restores_backend_settings_and_marker(environment, monkeypatch, tmp_path):
    root, directory, manifest = environment
    comfy = root / 'vendor/ComfyUI'
    comfy.mkdir(parents=True)
    (comfy / 'main.py').write_text('old backend')
    settings = root / 'config/control-panel-settings.json'
    write_json(settings, {'acceleration_mode': 'sage_attention', 'other': 'keep'})
    before = (root / 'config/h3-arm64-active.json').read_bytes()
    manifest.update(resources=[], wheels=[])
    write_json(root / 'scripts/h3-arm64-dependencies.json', manifest)
    offline = tmp_path / 'offline'
    offline.mkdir()
    import shutil
    shutil.copy2(directory / 'h3-arm64-support.zip', offline / 'h3-arm64-support.zip')
    monkeypatch.setattr(repair, 'preflight', lambda root: {'gpu_driver': 'N1X'})
    monkeypatch.setattr(repair, 'probe', Mock(side_effect=RuntimeError('CUDA test failure')))
    with pytest.raises(RuntimeError, match='CUDA test failure'):
        repair.repair(root, offline, Path('not-needed.exe'))
    assert (comfy / 'main.py').read_text() == 'old backend'
    assert json.loads(settings.read_text())['other'] == 'keep'
    assert (root / 'config/h3-arm64-active.json').read_bytes() == before
    result = next((root / 'logs/arm64-repair').glob('*/result.json'))
    assert json.loads(result.read_text())['activated'] is False


def test_zip_path_traversal_cannot_write_outside(tmp_path):
    archive = tmp_path / 'bad.zip'
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('../untouched.txt', 'bad')
    with pytest.raises(ValueError):
        repair.safe_unzip(archive, tmp_path / 'destination')
    assert not (tmp_path / 'untouched.txt').exists()


def test_success_and_rollback_preserve_user_data_and_later_settings(environment, monkeypatch, tmp_path):
    root, directory, manifest = environment
    comfy = root / 'vendor/ComfyUI'
    comfy.mkdir(parents=True)
    (comfy / 'main.py').write_text('original backend')
    (root / 'input').mkdir()
    (root / 'input/user.png').write_bytes(b'user data')
    settings = root / 'config/control-panel-settings.json'
    write_json(settings, {'acceleration_mode': 'turbo_8step_sage', 'other': 1})
    manifest.update(resources=[], wheels=[])
    write_json(root / 'scripts/h3-arm64-dependencies.json', manifest)
    offline = tmp_path / 'offline'
    offline.mkdir()
    import shutil
    shutil.copy2(directory / 'h3-arm64-support.zip', offline / 'h3-arm64-support.zip')
    monkeypatch.setattr(repair, 'preflight', lambda root: {'gpu_driver': 'N1X'})
    monkeypatch.setattr(repair, 'probe', lambda *args: {'cuda_tensor': True, 'sdpa': True, 'video_generation_verified': True, 'full_decode': True})
    repair.repair(root, offline, Path('not-needed.exe'))
    assert json.loads(settings.read_text())['acceleration_mode'] == 'turbo_8step'
    assert native.active(root)['python'].is_file()
    value = json.loads(settings.read_text())
    value['other'] = 2
    write_json(settings, value)
    repair.rollback(root)
    assert json.loads(settings.read_text()) == {'acceleration_mode': 'turbo_8step_sage', 'other': 2}
    assert (comfy / 'main.py').read_text() == 'original backend'
    assert (root / 'input/user.png').read_bytes() == b'user data'


def test_smoke_prompt_uses_real_workbench_graph_and_only_requested_models(tmp_path, monkeypatch):
    from app import h3_models
    download = Mock()
    monkeypatch.setattr(h3_models, 'prepare_models', download)
    graph = repair.smoke_prompt(tmp_path)
    classes = {value['class_type'] for value in graph.values()}
    assert {'MiniMaxH3ImageToVideo', 'SaveVideo', 'VAEDecodeAudio'} <= classes
    assert not classes & {'PathchSageAttentionKJ', 'FastH3VSAPatch', 'H3MemoryOptimization'}
    assert graph['9']['inputs']['steps'] == 4
    assert graph['92']['inputs']['filename_prefix'].startswith('arm64-repair/smoke-')
    download.assert_called_once()


def test_generation_failure_is_terminal_and_not_resubmitted(tmp_path):
    import io
    class Opener:
        def __init__(self):
            self.calls = []
        def open(self, request, timeout):
            self.calls.append(request)
            value = {'prompt_id': 'sample'} if len(self.calls) == 1 else {'sample': {'status': {'status_str': 'error'}}}
            return io.BytesIO(json.dumps(value).encode())
    opener = Opener()
    with pytest.raises(RuntimeError, match='实际生成失败'):
        repair.smoke_video(tmp_path, opener, 8188, {}, tmp_path)
    assert len(opener.calls) == 2


def test_missing_package_metadata_triggers_environment_repair(environment):
    root, directory, manifest = environment
    name = 'standalone-env/Lib/site-packages/comfy_kitchen-0.2.40.dist-info/METADATA'
    file = directory / name
    file.parent.mkdir(parents=True)
    file.write_bytes(b'Name: comfy-kitchen\nVersion: 0.2.40\n')
    manifest['runtime_files'] = {name: {'size': file.stat().st_size, 'sha256': native.digest(file)}}
    assert repair.verify_environment(directory, manifest).is_file()
    file.unlink()
    with pytest.raises(ValueError, match='资源缺失'):
        repair.verify_environment(directory, manifest)


def test_failed_device_validation_reuses_verified_staging_without_extracting_again(environment, monkeypatch, tmp_path):
    root,directory,manifest=environment
    prepared=directory.with_name('test.preparing-previous')
    directory.rename(prepared)
    manifest.update(resources=[],wheels=[])
    write_json(root/'scripts/h3-arm64-dependencies.json',manifest)
    offline=tmp_path/'offline';offline.mkdir()
    import shutil
    shutil.copy2(prepared/'h3-arm64-support.zip',offline/'h3-arm64-support.zip')
    monkeypatch.setattr(repair,'preflight',lambda root:{'gpu_driver':'N1X'})
    probe=Mock(side_effect=RuntimeError('driver not ready'))
    monkeypatch.setattr(repair,'probe',probe)
    extract=Mock(side_effect=AssertionError('verified environment must not be extracted again'))
    monkeypatch.setattr(repair.subprocess,'run',extract)
    for attempt in range(2):
        with pytest.raises(RuntimeError,match='driver not ready'):repair.repair(root,offline,Path('not-needed.exe'))
    extract.assert_not_called()
    assert probe.call_count==2
    assert len(list(prepared.parent.glob('test.preparing-*')))==1
