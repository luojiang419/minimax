"""Windows on ARM 兼容：工作台的 x64 后端由系统模拟运行，需要绕开不兼容的原生路径。

随工作台分发的 Python、PyTorch、CUDA 用户态驱动都是 win_amd64，在 Windows on
ARM 主机上通过 x64 模拟执行。模拟层放行常规 CUDA 计算，但会在这两条路径上崩溃：

- DynamicVRAM 的虚拟显存管理（comfy_aimdo）在 nvcuda64.dll 中触发非法指令，
  整个 ComfyUI 进程被系统结束；
- cuDNN 的 SDPA 后端对 H3 的注意力形状无法建立执行计划，采样直接报错。

因此 ARM 主机改用按显存估算的加载方式（关闭 DynamicVRAM），并在启动前装一个
兼容节点，把 cuDNN 从 SDPA 后端优先级里移除。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from importlib import metadata
from pathlib import Path

from .python_runtime import windows_x64_python

COMPAT_NODE = "minimax_arm_compat"
COMPAT_NODE_SOURCE = Path("comfy_extensions") / COMPAT_NODE / "__init__.py"


@lru_cache(maxsize=1)
def windows_arm_host() -> bool:
    """主机是否为 ARM64 Windows。

    x64 模拟进程里 ``PROCESSOR_ARCHITECTURE`` 和 GetNativeSystemInfo 都报
    AMD64，只有 platform.machine() 读注册表里的原生架构，能给出 ARM64。
    """
    if sys.platform != 'win32':
        return False
    signals = [platform.machine(), os.environ.get('PROCESSOR_ARCHITEW6432', ''), os.environ.get('PROCESSOR_ARCHITECTURE', '')]
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment') as key:
            signals.append(winreg.QueryValueEx(key, 'PROCESSOR_ARCHITECTURE')[0])
    except (ImportError, OSError):
        pass
    return any(str(value).lower() in {'arm64', 'aarch64'} for value in signals)


def arm_compat_enabled() -> bool:
    return windows_arm_host() and windows_x64_python()


def runtime_profile() -> dict:
    host_arm = windows_arm_host()
    return {'host_architecture': 'arm64' if host_arm else platform.machine().lower(),
            'python_architecture': 'amd64' if windows_x64_python() else platform.machine().lower(),
            'strategy': 'windows-arm64-x64-compat' if arm_compat_enabled() else
                        'windows-arm64-native' if host_arm else 'standard',
            'compatibility_version': '1.0.0' if arm_compat_enabled() else None}


def preserved_backend(root: Path, comfy_dir: Path) -> bool:
    """只保留指定的实机兼容快照；缺关键文件、解释器或版本不匹配时不放行。"""
    if not arm_compat_enabled():
        return False
    manifest_path = root / 'scripts/h3-arm-compat.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    version_path = comfy_dir / 'comfyui_version.py'
    version = version_path.read_text(encoding='utf-8') if version_path.is_file() else ''
    match = re.search(r'__version__\s*=\s*[\'"]([\d.]+)', version)
    if not match or match[1] != manifest['preserve_backend']['comfy_version']:
        return False
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError('此 ARM 兼容快照需要随包的 x64 Python 3.12，请使用配套运行时')
    missing = [name for name in manifest['preserve_backend']['required_files'] if not (comfy_dir / name).is_file()]
    if missing:
        raise RuntimeError('ARM 兼容后端缺少关键文件，未覆盖原环境：' + '、'.join(missing))
    try:
        torch_version = metadata.version('torch')
    except metadata.PackageNotFoundError as exc:
        raise RuntimeError('ARM 兼容环境缺少 PyTorch，请恢复配套的 x64 运行时') from exc
    if not torch_version.startswith(manifest['preserve_backend']['torch_prefix']):
        raise RuntimeError('ARM 兼容快照的 PyTorch 与已验证方案不匹配，请使用配套的 x64 运行时')
    return True


def backend_receipt(root: Path, comfy_dir: Path) -> dict:
    manifest = json.loads((root / 'scripts/h3-arm-compat.json').read_text(encoding='utf-8'))
    files = manifest['preserve_backend']['required_files']
    return {**runtime_profile(), 'backend_version': manifest['preserve_backend']['comfy_version'],
            'preserved': True, 'torch': metadata.version('torch'),
            'files': {name: hashlib.sha256((comfy_dir / name).read_bytes()).hexdigest() for name in files}}


def prepare_optional_dependencies(root: Path, comfy_dir: Path, emit=lambda *_: None) -> None:
    if not arm_compat_enabled() or not (comfy_dir / 'custom_nodes/ComfyUI-GGUF').is_dir():
        return
    python = os.environ.get('MINIMAX_COMFY_PYTHON', sys.executable)
    options = {'stdout': subprocess.PIPE, 'stderr': subprocess.STDOUT, 'text': True,
               'encoding': 'utf-8', 'errors': 'replace', 'creationflags': subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0}
    try:
        if subprocess.run([python, '-c', 'import gguf'], timeout=20, **options).returncode == 0:
            return
        emit(0, '正在补齐 ARM 兼容环境的 GGUF 依赖')
        result = subprocess.run([python, '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input',
                                 'gguf==0.19.0', '-i', 'https://pypi.tuna.tsinghua.edu.cn/simple'],
                                timeout=180, **options)
        if result.returncode == 0:
            return
    except (OSError, subprocess.SubprocessError):
        pass
    import logging
    logging.getLogger(__name__).warning('GGUF 依赖未补齐，基础 H3 视频可继续使用；GGUF 工作流需联网后重试')


def install_compat_node(root: Path, comfy_dir: Path) -> bool:
    """把注意力后端兼容节点放进 ComfyUI；后端快照更新后启动时会重新放回。"""
    if not arm_compat_enabled():
        return False
    source = root / COMPAT_NODE_SOURCE
    if not source.is_file():
        raise RuntimeError('ARM 注意力兼容组件缺失，请重新安装完整工作台升级包')
    target = comfy_dir / "custom_nodes" / COMPAT_NODE / "__init__.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or target.read_bytes() != source.read_bytes():
        shutil.copy2(source, target)
    return True


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='显示实际主机与 Python 运行架构')
    parser.parse_args()
    print(json.dumps(runtime_profile(), ensure_ascii=False))
