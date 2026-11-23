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
