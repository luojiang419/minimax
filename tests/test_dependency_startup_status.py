"""启动检查与实际修复必须区分，避免常规检查误报下载。"""
from unittest.mock import patch
from app.comfy_client import ComfyClient

def test_normal_check_never_reports_installation(tmp_path):
    client=ComfyClient();states=[]
    def prepare(root,comfy,emit,before):
        emit(0,'正在检查本地运行环境，已有依赖不会重复下载');states.append(client.startup_status()['state'])
        emit(100,'本地 H3 依赖已齐全');states.append(client.startup_status()['state'])
    with patch('app.comfy_client.ROOT_DIR',tmp_path),patch('app.h3_dependencies.prepare_h3_dependencies',prepare):
        client._prepare_dependencies()
    assert states==['checking_dependencies','checking_dependencies']
    assert client.startup_status()['state']=='starting'

def test_only_real_repair_reports_installation(tmp_path):
    client=ComfyClient();states=[]
    def prepare(root,comfy,emit,before):
        emit(0,'正在检查本地运行环境，已有依赖不会重复下载');states.append(client.startup_status()['state'])
        emit(0,'检测到缺失或损坏的依赖，正在准备修复');states.append(client.startup_status()['state'])
        emit(20,'正在下载依赖');states.append(client.startup_status()['state'])
    with patch('app.comfy_client.ROOT_DIR',tmp_path),patch('app.h3_dependencies.prepare_h3_dependencies',prepare):
        client._prepare_dependencies()
    assert states==['checking_dependencies','preparing_dependencies','preparing_dependencies']


def test_completed_version_skips_startup_until_upgrade(tmp_path):
    import json
    import pytest
    from app.h3_dependencies import prepare_h3_startup

    comfy = tmp_path / 'vendor/ComfyUI'
    comfy.mkdir(parents=True)
    (comfy / 'main.py').touch()
    version = tmp_path / 'web/studio/version.json'
    version.parent.mkdir(parents=True)
    version.write_text('{"version":"0.4.201"}')
    marker = tmp_path / 'outputs/runtime/h3-startup-check.json'
    with patch('app.h3_dependencies.prepare_h3_dependencies') as prepare, \
         patch('app.arm_compat.prepare_optional_dependencies') as optional:
        prepare_h3_startup(tmp_path, comfy, None, None)
        prepare_h3_startup(tmp_path, comfy, None, None)
        assert prepare.call_count == optional.call_count == 1
        assert json.loads(marker.read_text()) == {'version': '0.4.201'}

        version.write_text('{"version":"0.4.202"}')
        prepare.side_effect = RuntimeError('first check failed')
        with pytest.raises(RuntimeError, match='first check failed'):
            prepare_h3_startup(tmp_path, comfy, None, None)
        assert json.loads(marker.read_text()) == {'version': '0.4.201'}
        prepare.side_effect = None
        prepare_h3_startup(tmp_path, comfy, None, None)
        prepare_h3_startup(tmp_path, comfy, None, None)
        assert prepare.call_count == 3 and optional.call_count == 2
        assert json.loads(marker.read_text()) == {'version': '0.4.202'}
