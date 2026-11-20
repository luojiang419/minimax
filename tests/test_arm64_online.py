"""在线 ARM64 发布合同、资源恢复与重试边界。"""
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import arm64_dependencies as deps, arm64_runtime as native
from scripts import repair_arm64 as repair

ROOT = Path(__file__).resolve().parents[1]


def test_complete_published_arm_snapshot_and_release_sources():
    manifest = deps.load(ROOT)
    assert len(manifest['runtime_files']) > 39000
    assert len(deps.assets(manifest)) == 11
    assert all(spec['urls'][0].startswith('https://modelscope.cn/') for _, spec in deps.assets(manifest))
    from scripts.installer.check_h3_release import archive_items, public_manifest_url
    assert archive_items(manifest) == deps.assets(manifest)
    assert public_manifest_url(manifest) == manifest['manifest_url']


@pytest.mark.parametrize('change', ['external_url', 'missing_tool', 'missing_torch', 'path_escape', 'wrong_arch'])
def test_incomplete_or_unpinned_snapshot_is_rejected(change):
    manifest = copy.deepcopy(deps.load(ROOT))
    if change == 'external_url':manifest['resources'][0]['urls'] = ['https://github.com/unpinned/latest']
    if change == 'missing_tool':manifest['tools'] = manifest['tools'][1:]
    if change == 'missing_torch':manifest['runtime_files'].pop('standalone-env/Lib/site-packages/torch/_C.cp313-win_arm64.pyd')
    if change == 'path_escape':manifest['support']['files']['../outside'] = 'a' * 64
    if change == 'wrong_arch':manifest['platform'] = 'win_amd64'
    with pytest.raises(ValueError):deps.validate(manifest)


def test_x64_auto_detection_never_creates_runtime_or_downloads(tmp_path, monkeypatch):
    monkeypatch.setattr(deps, 'is_windows_arm64', lambda: False)
    download = Mock(side_effect=AssertionError('x64 must not download ARM files'))
    monkeypatch.setattr(deps, 'download_resources', download)
    assert deps.ensure(tmp_path) is False
    assert list(tmp_path.iterdir()) == []


def test_valid_environment_is_reused_without_second_video(tmp_path, monkeypatch):
    monkeypatch.setattr(deps, 'is_windows_arm64', lambda: True)
    monkeypatch.setattr(repair, 'validate_root', lambda root: Path(root))
    monkeypatch.setattr(deps, 'load', lambda root: {'version': 'test'})
    monkeypatch.setattr(native, 'active', lambda root: {'directory': tmp_path})
    monkeypatch.setattr(repair, 'verify_environment', lambda *args: True)
    monkeypatch.setattr(native, 'prepare_dependencies', lambda *args: False)
    prepare = Mock(side_effect=AssertionError('must reuse healthy environment'))
    monkeypatch.setattr(deps, 'download_resources', prepare)
    assert deps.ensure(tmp_path) is False
    prepare.assert_not_called()


def test_busy_backend_stops_repair_without_downloading(tmp_path, monkeypatch):
    monkeypatch.setattr(deps, 'is_windows_arm64', lambda: True)
    monkeypatch.setattr(repair, 'validate_root', lambda root: Path(root))
    monkeypatch.setattr(deps, 'load', lambda root: {'version': 'test'})
    monkeypatch.setattr(native, 'active', lambda root: None)
    download = Mock()
    monkeypatch.setattr(deps, 'download_resources', download)
    before = Mock(side_effect=RuntimeError('busy generation'))
    with pytest.raises(RuntimeError, match='busy generation'):deps.ensure(tmp_path, before_install=before)
    before.assert_called_once()
    download.assert_not_called()
    assert json.loads((tmp_path/'logs/arm64-auto-last-error.json').read_text())['ready'] is False


def test_online_first_install_uses_managed_cache_and_real_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(deps, 'is_windows_arm64', lambda: True)
    monkeypatch.setattr(repair, 'validate_root', lambda root: Path(root))
    monkeypatch.setattr(deps, 'load', lambda root: {'version': 'test'})
    monkeypatch.setattr(native, 'active', lambda root: None)
    monkeypatch.setattr(repair, 'preflight', Mock(return_value={'gpu': 'N1X'}))
    cache = tmp_path/'cache';(cache/'tools').mkdir(parents=True)
    for name in ('ffmpeg.exe','ffprobe.exe','7z.exe'):(cache/'tools'/name).write_bytes(b'verified')
    monkeypatch.setattr(deps, 'download_resources', lambda *args: cache)
    transaction = Mock()
    monkeypatch.setattr(repair, 'repair', transaction)
    assert deps.ensure(tmp_path, maintenance=True)
    assert transaction.call_args.kwargs['online'] is True
    assert transaction.call_args.kwargs['maintenance'] is True
    assert (tmp_path/'runtime/ffmpeg/ffmpeg.exe').read_bytes() == b'verified'


def test_corrupt_existing_model_replaced_only_after_verified_download(tmp_path, monkeypatch):
    from app import h3_models, clone_depth_runtime
    models = tmp_path/'vendor/ComfyUI/models';file=models/'vae/test.safetensors'
    file.parent.mkdir(parents=True);file.write_bytes(b'broken!')
    data=b'correct';spec={'size':len(data),'sha256':hashlib.sha256(data).hexdigest(),'urls':['https://example.invalid/model']}
    monkeypatch.setattr(h3_models, 'load_manifest', lambda root: {'models':{'vae/test.safetensors':spec}})
    def download(urls,target,spec,emit):
        assert file.read_bytes()==b'broken!'
        target.write_bytes(data)
        return target
    monkeypatch.setattr(clone_depth_runtime, 'download_verified', download)
    assert repair.repair_corrupt_models(tmp_path, lambda *_:None)
    assert file.read_bytes()==data
    assert next(file.parent.glob('*.arm64-corrupt-*')).read_bytes()==b'broken!'


def test_failed_model_download_preserves_original(tmp_path, monkeypatch):
    from app import h3_models, clone_depth_runtime
    file=tmp_path/'vendor/ComfyUI/models/vae/test.safetensors';file.parent.mkdir(parents=True);file.write_bytes(b'broken!')
    spec={'size':7,'sha256':hashlib.sha256(b'correct').hexdigest(),'urls':['https://example.invalid/model']}
    monkeypatch.setattr(h3_models, 'load_manifest', lambda root:{'models':{'vae/test.safetensors':spec}})
    monkeypatch.setattr(clone_depth_runtime, 'download_verified', Mock(side_effect=RuntimeError('network failed')))
    with pytest.raises(RuntimeError, match='network failed'):repair.repair_corrupt_models(tmp_path, lambda *_:None)
    assert file.read_bytes()==b'broken!'
