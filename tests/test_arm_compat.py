"""主机/解释器分离、已验证 ARM 兼容快照、Sage 降级与安装检测。"""
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import arm_compat as arm, python_runtime, h3_memory, config, h3_dependencies, comfy_client, service_endpoints
from app.h3_workflow import build_prompt, sanitize_request

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def clear_architecture_cache():
    arm.windows_arm_host.cache_clear();h3_memory.gpu_compute_capability.cache_clear()
    yield
    arm.windows_arm_host.cache_clear();h3_memory.gpu_compute_capability.cache_clear()


@pytest.mark.parametrize('host,interpreter,expected',[
    ('ARM64','win-amd64',True),('aarch64','win-amd64',True),('AMD64','win-amd64',False),('ARM64','win-arm64',False),
])
def test_host_and_interpreter_architectures_are_independent(monkeypatch,host,interpreter,expected):
    monkeypatch.setattr(arm.sys,'platform','win32')
    monkeypatch.setattr(arm.platform,'machine',lambda:host)
    monkeypatch.setattr(python_runtime.sysconfig,'get_platform',lambda:interpreter)
    monkeypatch.setitem(sys.modules,'winreg',None)
    monkeypatch.delenv('PROCESSOR_ARCHITEW6432',raising=False);monkeypatch.delenv('PROCESSOR_ARCHITECTURE',raising=False)
    assert arm.arm_compat_enabled() is expected
    assert python_runtime.windows_x64_python() == (interpreter=='win-amd64')


def test_emulated_process_uses_native_registry_signal(monkeypatch):
    monkeypatch.setattr(arm.sys,'platform','win32');monkeypatch.setattr(arm.platform,'machine',lambda:'AMD64')
    class Key:
        def __enter__(self):return self
        def __exit__(self,*_):pass
    monkeypatch.setitem(sys.modules,'winreg',SimpleNamespace(HKEY_LOCAL_MACHINE=0,OpenKey=lambda *_:Key(),QueryValueEx=lambda *_:('ARM64',1)))
    assert arm.windows_arm_host()


@pytest.mark.parametrize('compatible,capability,requested,expected',[
    (True,(12,1),'sage_attention','standard'),(True,(12,1),'turbo_8step_sage','turbo_8step'),
    (True,None,'sage_attention','standard'),(True,(8,9),'sage_attention','sage_attention'),
    (False,(12,1),'sage_attention','sage_attention'),(True,(12,1),'turbo_8step','turbo_8step'),
    (True,(12,1),'vsa_4step','standard'),(False,(12,1),'vsa_4step','vsa_4step'),
])
def test_effective_mode_preserves_turbo_and_x64_behaviour(monkeypatch,compatible,capability,requested,expected):
    monkeypatch.setattr(arm,'arm_compat_enabled',lambda:compatible)
    monkeypatch.setattr(h3_memory,'gpu_compute_capability',lambda:capability)
    assert config.compatible_acceleration_mode(requested)==expected


def legacy(root,monkeypatch):
    manifest=json.loads((ROOT/'scripts/h3-arm-compat.json').read_text())
    (root/'scripts').mkdir();(root/'scripts/h3-arm-compat.json').write_text(json.dumps(manifest))
    comfy=root/'vendor/ComfyUI'
    for relative in manifest['preserve_backend']['required_files']:
        p=comfy/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('original core')
    (comfy/'comfyui_version.py').write_text('__version__ = "0.33.4"')
    monkeypatch.setattr(arm,'arm_compat_enabled',lambda:True)
    monkeypatch.setattr(arm.metadata,'version',lambda _:'2.11.0+cu128')
    return comfy


def test_verified_legacy_backend_preserves_files_and_avoids_overlay_download(tmp_path,monkeypatch):
    comfy=legacy(tmp_path,monkeypatch)
    (comfy/'models').mkdir();(comfy/'models/user.safetensors').write_bytes(b'user model')
    before={p.relative_to(comfy):p.read_bytes() for p in comfy.rglob('*') if p.is_file()}
    download=Mock();monkeypatch.setattr(h3_dependencies,'download_verified',download)
    assert not h3_dependencies.prepare_h3_dependencies(tmp_path,comfy)
    assert h3_dependencies.backend_python_path(tmp_path) is None
    assert before=={p.relative_to(comfy):p.read_bytes() for p in comfy.rglob('*') if p.is_file()}
    download.assert_not_called()
    receipt=json.loads((tmp_path/'outputs/runtime/arm-compat-backend.json').read_text())
    assert receipt['preserved'] and len(receipt['files'])==7


def test_partial_legacy_snapshot_stops_without_overwriting(tmp_path,monkeypatch):
    comfy=legacy(tmp_path,monkeypatch);(comfy/'comfy_extras/nodes_minimax_h3.py').unlink()
    with pytest.raises(RuntimeError,match='缺少关键文件'):
        h3_dependencies.prepare_h3_dependencies(tmp_path,comfy)
    assert (comfy/'main.py').read_text()=='original core'


def test_newer_backend_still_uses_standard_dependency_checks(tmp_path,monkeypatch):
    comfy=legacy(tmp_path,monkeypatch);(comfy/'comfyui_version.py').write_text('__version__ = "0.43.0"')
    assert arm.preserved_backend(tmp_path,comfy) is False
    monkeypatch.setattr(arm.metadata,'version',lambda _:'2.9.0+cu130')
    (comfy/'comfyui_version.py').write_text('__version__ = "0.33.4"')
    with pytest.raises(RuntimeError,match='PyTorch'):
        arm.preserved_backend(tmp_path,comfy)


@pytest.mark.parametrize('arm_mode,version,compiler',[(True,'0.33.4',False),(True,'0.43.0',True),(False,'0.43.0',True)])
def test_comfy_launch_arguments_match_host_and_installed_version(tmp_path,monkeypatch,arm_mode,version,compiler):
    comfy=tmp_path/'comfy';comfy.mkdir();(comfy/'comfyui_version.py').write_text(f'__version__="{version}"')
    monkeypatch.setattr(arm,'arm_compat_enabled',lambda:arm_mode)
    monkeypatch.setattr(comfy_client,'COMFY_DIR',comfy)
    monkeypatch.setattr(h3_dependencies,'load_manifest',lambda *_:{'launch_args':['--disable-comfy-compiler']})
    command=comfy_client._build_comfy_command()
    assert ('--disable-dynamic-vram' in command)==arm_mode
    assert ('--lowvram' in command)==(not arm_mode)
    assert ('--disable-comfy-compiler' in command)==compiler


def test_explicit_sage_graph_is_also_adapted_on_arm(monkeypatch):
    monkeypatch.setattr(arm,'arm_compat_enabled',lambda:True)
    monkeypatch.setattr(h3_memory,'gpu_compute_capability',lambda:(12,1))
    request=sanitize_request({'prompt':'a red apple','resolution':'0.2MP 16:9 - 608x352','duration':1,'steps':4})
    graph=build_prompt(request,acceleration_mode='sage_attention')
    assert not any('SageAttention' in node['class_type'] for node in graph.values())


def test_legacy_arm_video_avoids_aimdo_and_leaves_existing_workflow_overlay_alone(tmp_path, monkeypatch):
    comfy = legacy(tmp_path, monkeypatch)
    request = sanitize_request({'prompt': 'a test', 'steps': 4, 'memory_chunk_rows': 1024})
    graph = build_prompt(request, acceleration_mode='standard')
    nodes = {node['class_type'] for node in graph.values()}
    assert 'H3MemoryOptimization' not in nodes and 'H3AIMDOResidencyLimiter' not in nodes
    download = Mock()
    monkeypatch.setattr(h3_dependencies, 'download_verified', download)
    with pytest.raises(RuntimeError, match='需要新版 ComfyUI'):
        h3_dependencies.prepare_h3_dependencies(tmp_path, comfy, manifest_name='scripts/qwen21-dependencies.json')
    download.assert_not_called()


def test_compat_node_install_is_idempotent_and_required_only_on_arm(tmp_path,monkeypatch):
    monkeypatch.setattr(arm,'arm_compat_enabled',lambda:False)
    assert not arm.install_compat_node(tmp_path,tmp_path/'comfy')
    monkeypatch.setattr(arm,'arm_compat_enabled',lambda:True)
    with pytest.raises(RuntimeError,match='组件缺失'):arm.install_compat_node(tmp_path,tmp_path/'comfy')
    source=tmp_path/arm.COMPAT_NODE_SOURCE;source.parent.mkdir(parents=True);source.write_text('safe node')
    assert arm.install_compat_node(tmp_path,tmp_path/'comfy')
    target=tmp_path/'comfy/custom_nodes/minimax_arm_compat/__init__.py';modified=target.stat().st_mtime_ns
    assert arm.install_compat_node(tmp_path,tmp_path/'comfy')
    assert target.stat().st_mtime_ns==modified


@pytest.mark.parametrize('same_root,owned,expected',[(True,True,12345),(False,True,None),(True,False,None)])
def test_pid_zero_fallback_requires_project_and_process_ownership(tmp_path,monkeypatch,same_root,owned,expected):
    monkeypatch.setattr(arm,'arm_compat_enabled',lambda:True)
    response=io.BytesIO(json.dumps({'pid':12345,'compatibility_version':'1.0.0','project_root':str(tmp_path if same_root else tmp_path/'other')}).encode())
    monkeypatch.setattr(service_endpoints.urllib.request,'build_opener',lambda *_:SimpleNamespace(open=lambda *_,**__:response))
    monkeypatch.setattr(service_endpoints,'inspect_service',lambda *_:owned)
    assert service_endpoints.compat_backend_pid(tmp_path,8188)==expected


@pytest.mark.skipif(os.name!='nt',reason='实际运行 Windows PowerShell 安装检测脚本')
def test_installer_profile_reads_pe_and_preserves_user_data(tmp_path):
    script=ROOT/'scripts/configure_hardware.ps1'
    python=tmp_path/'runtime/python/python.exe';python.parent.mkdir(parents=True)
    raw=bytearray(128);struct.pack_into('<H',raw,0,0x5A4D);struct.pack_into('<I',raw,0x3c,64)
    struct.pack_into('<IH',raw,64,0x4550,0x8664);python.write_bytes(raw)
    core=tmp_path/'vendor/ComfyUI/main.py';core.parent.mkdir(parents=True);core.write_text('user core')
    node=tmp_path/arm.COMPAT_NODE_SOURCE;node.parent.mkdir(parents=True);node.write_text('compat node')
    user=tmp_path/'input/user.png';user.parent.mkdir();user.write_bytes(b'keep')
    command=f". '{script}'; function Get-H3HostArchitecture {{ return 'arm64' }}; Set-H3InstallProfile '{tmp_path}' | ConvertTo-Json"
    result=subprocess.run(['powershell','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-Command',command],capture_output=True,text=True,encoding='utf-8',errors='replace',check=True)
    profile=json.loads(result.stdout)
    assert profile['host_architecture']=='arm64' and profile['python_architecture']=='amd64'
    assert profile['strategy']=='windows-arm64-x64-compat'
    assert json.loads((tmp_path/'config/hardware-profile.json').read_text())==profile
    assert (tmp_path/'vendor/ComfyUI/custom_nodes/minimax_arm_compat/__init__.py').read_text()=='compat node'
    assert user.read_bytes()==b'keep' and core.read_text()=='user core'


def test_attention_compatibility_excludes_only_cudnn_and_exports_ownership(monkeypatch):
    import asyncio
    import runpy
    from types import ModuleType
    torch=ModuleType('torch');torch.__path__=[]
    nn=ModuleType('torch.nn');nn.__path__=[]
    attention=ModuleType('torch.nn.attention')
    attention.SDPBackend=SimpleNamespace(CUDNN_ATTENTION='cudnn')
    torch.nn=nn;nn.attention=attention
    comfy=ModuleType('comfy');comfy.__path__=[]
    ops=ModuleType('comfy.ops');ops.SDPA_BACKEND_PRIORITY=['flash','cudnn','efficient','math'];comfy.ops=ops
    routes={}
    class Routes:
        def get(self,path):
            def bind(fn):routes[path]=fn;return fn
            return bind
    for name,module in {'torch':torch,'torch.nn':nn,'torch.nn.attention':attention,'comfy':comfy,'comfy.ops':ops,
                        'aiohttp':SimpleNamespace(web=SimpleNamespace(json_response=lambda value:value)),
                        'server':SimpleNamespace(PromptServer=SimpleNamespace(instance=SimpleNamespace(routes=Routes())))}.items():
        monkeypatch.setitem(sys.modules,name,module)
    monkeypatch.setenv('MINIMAX_ARM_COMPAT','1');monkeypatch.setenv('MINIMAX_PROJECT_ROOT',str(ROOT))
    runpy.run_path(str(ROOT/'comfy_extensions/minimax_arm_compat/__init__.py'))
    assert ops.SDPA_BACKEND_PRIORITY==['flash','efficient','math']
    identity=asyncio.run(routes['/minimax/arm-compat'](None))
    assert identity['project_root']==str(ROOT) and identity['pid']==os.getpid()
