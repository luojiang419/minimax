"""离线资源构建门禁及 Windows 真实进程/安装验证。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / 'scripts/installer'
spec = importlib.util.spec_from_file_location('offline_builder', INSTALLER / 'build_offline_resources.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
spec = importlib.util.spec_from_file_location('offline_verifier', INSTALLER / 'verify_offline_resources.py')
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


@pytest.mark.parametrize('path', ['../bad', '/absolute', 'a/../bad', 'C:/bad', 'a\\..\\bad', 'a/./bad', 'a//bad', 'a"b', 'a\nb'])
def test_unsafe_paths_rejected(path):
    with pytest.raises(ValueError):
        builder.relative_path(path)


def test_snapshot_preserves_committed_turing_contract(tmp_path):
    builder.export_snapshot(ROOT, '2add000', tmp_path)
    manifest = builder.read(tmp_path / 'scripts/h3-dependencies.json')
    assert manifest['version'] == '20261025-turing-1'
    assert 'h3-turing-fp32-fallback' in manifest['features']
    complete = builder.model_catalog(tmp_path)
    h3 = builder.model_catalog(tmp_path, 'h3')
    assert set(h3) <= set(complete)
    assert len(h3) == 8
    assert any('fastvideo_vsa' in p for p in complete)
    assert any('VOSR2/checkpoints/ema_model' in p for p in complete)
    assert any('qwen-image-2.1-UC-Q6_K.gguf' in p for p in complete)


def test_bad_archive_rejected_before_extract(tmp_path):
    archive = tmp_path / 'bad.zip'
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('../outside', 'bad')
    expected = {'size': archive.stat().st_size, 'sha256': builder.digest(archive)}
    with pytest.raises(ValueError, match='非法资源路径'):
        builder.extract_verified(archive, expected, tmp_path / 'extracted')
    assert not (tmp_path / 'outside').exists()


def test_archive_content_and_size_are_verified(tmp_path):
    archive = tmp_path / 'ok.zip'
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('python/ok.py', 'ok')
    expected = {'size': archive.stat().st_size, 'sha256': builder.digest(archive),
                'files': {'python/ok.py': '0' * 64}}
    with pytest.raises(ValueError, match='逐文件校验失败'):
        builder.extract_verified(archive, expected, tmp_path / 'extracted')
    expected['sha256'] = '0' * 64
    with pytest.raises(ValueError, match='ZIP 缺失或校验失败'):
        builder.extract_verified(archive, expected, tmp_path / 'extracted')


def test_payload_hash_detects_same_size_corruption(tmp_path):
    file = tmp_path / 'model.bin'
    file.write_bytes(b'1234')
    payload = builder.Payload()
    payload.add(file, 'models/model.bin', True, {'size': 4, 'sha256': hashlib.sha256(b'1234').hexdigest()})
    cache = tmp_path / 'cache.json'
    payload.verify(cache)
    file.write_bytes(b'5678')
    with pytest.raises(ValueError, match='SHA-256 不匹配'):
        payload.verify(cache)


def test_verifier_rejects_missing_or_partial_models(tmp_path):
    manifest = {'files': [{'path': 'models/a.bin', 'size': 4}]}
    with pytest.raises(RuntimeError, match='资源缺失'):
        verifier.check_files(tmp_path, manifest)
    (tmp_path / 'models').mkdir()
    (tmp_path / 'models/a.bin').write_bytes(b'1')
    with pytest.raises(RuntimeError, match='资源缺失'):
        verifier.check_files(tmp_path, manifest)


def test_existing_probe_repairs_only_failed_component(tmp_path, monkeypatch):
    def import_module(name):
        if name == 'numpy':
            raise ImportError('broken numpy')
        return object()
    monkeypatch.setattr(verifier.importlib, 'import_module', import_module)
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(__version__='2.11.0+cu128', cuda=SimpleNamespace(is_available=lambda: False)))
    result = verifier.probe_existing(tmp_path, {'dependency_version': 'fixture', 'profile': 'h3', 'environment': {'torch': '2.11.0+cu128'}})
    assert result['repair_prefixes']
    assert all('/numpy' in path for path in result['repair_prefixes'])
    assert result['hardware_error']


def test_driver_problem_does_not_trigger_runtime_reinstall(tmp_path, monkeypatch):
    monkeypatch.setattr(verifier.importlib, 'import_module', lambda name: object())
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(__version__='2.11.0+cu128', cuda=SimpleNamespace(is_available=lambda: False)))
    result = verifier.probe_existing(tmp_path, {'dependency_version': 'fixture', 'profile': 'h3', 'environment': {'torch': '2.11.0+cu128'}})
    assert result['repair_prefixes'] == []
    assert result['hardware_error']


def test_media_layout_supports_cross_volume_offsets(tmp_path):
    source = tmp_path / 'model'
    source.write_bytes(b'abcdefghijk')
    writer = builder.MediaWriter(tmp_path, limit=4)
    asset = writer.add(source, builder.digest(source))
    writer.close_volume()
    assert [part['size'] for part in asset['parts']] == [4, 4, 3]
    assert b''.join((tmp_path / part['name']).read_bytes() for part in asset['parts']) == source.read_bytes()
    assert all(len(volume['sha256']) == 64 for volume in writer.volumes)


WINDOWS = pytest.mark.skipif(os.name != 'nt', reason='Windows installer process contract')


def guard(*args):
    return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
        '-File', str(INSTALLER / 'offline-resource-guard.ps1'), *map(str, args)],
        capture_output=True, timeout=45)


def fixture_root(path: Path):
    (path / 'app').mkdir(parents=True)
    (path / 'app/server.py').write_text('import time; time.sleep(120)', encoding='utf-8')
    (path / 'MiniMax-H3-Workbench.exe').write_bytes(b'fixture')
    return path


def fixture_plan(path: Path, files=()):
    path.write_text(json.dumps({'schema': 1, 'application_version': '0.4.155', 'files': list(files)}), encoding='utf-8')
    return path


@WINDOWS
def test_detect_portable_install_with_unicode_spaces(tmp_path):
    root = fixture_root(tmp_path / '工作台 空格')
    result = tmp_path / 'found.txt'
    completed = guard('-Action', 'Detect', '-Adjacent', root, '-ResultFile', result)
    assert completed.returncode == 0, completed.stderr
    # Running installations may be found first; at least the explicit adjacent
    # path wins in the test host, which has no installed fixture running.
    assert result.read_text(encoding='utf-8') == str(root)


@WINDOWS
def test_guard_rejects_source_checkout(tmp_path):
    root = fixture_root(tmp_path / 'checkout')
    (root / '.git').mkdir()
    result = guard('-Action', 'Prepare', '-Root', root, '-Manifest', fixture_plan(tmp_path / 'plan.json'))
    assert result.returncode != 0
    assert not (root / 'logs').exists()


@WINDOWS
def test_guard_stops_only_target_backend_and_preserves_other_installation(tmp_path):
    root = fixture_root(tmp_path / '目标 安装')
    foreign = fixture_root(tmp_path / '其他 安装')
    processes = [subprocess.Popen([sys.executable, str(path / 'app/server.py')], creationflags=subprocess.CREATE_NO_WINDOW)
                 for path in (root, foreign)]
    try:
        time.sleep(.3)
        plan = fixture_plan(tmp_path / 'plan.json')
        result = guard('-Action', 'Prepare', '-Root', root, '-Manifest', plan, '-GraceSeconds', 0)
        assert result.returncode == 0, result.stderr
        processes[0].wait(timeout=5)
        assert processes[1].poll() is None
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)


@WINDOWS
def test_space_failure_does_not_stop_running_backend(tmp_path):
    root = fixture_root(tmp_path / 'target')
    process = subprocess.Popen([sys.executable, str(root / 'app/server.py')], creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        plan = fixture_plan(tmp_path / 'plan.json', [{'path': 'models/huge.bin', 'model': True, 'size': 2**60}])
        result = guard('-Action', 'Prepare', '-Root', root, '-Manifest', plan, '-GraceSeconds', 0)
        assert result.returncode != 0
        assert process.poll() is None
    finally:
        process.terminate()
        process.wait(timeout=5)


@WINDOWS
def test_guard_rejects_junction_without_writing_outside(tmp_path):
    root = fixture_root(tmp_path / 'target')
    outside = tmp_path / 'outside'
    outside.mkdir()
    junction = root / 'models'
    result = subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(junction), str(outside)], capture_output=True)
    assert result.returncode == 0
    try:
        plan = fixture_plan(tmp_path / 'plan.json', [{'path': 'models/a.bin', 'model': True, 'size': 4}])
        result = guard('-Action', 'Prepare', '-Root', root, '-Manifest', plan)
        assert result.returncode != 0
        assert not list(outside.iterdir())
    finally:
        junction.rmdir()
