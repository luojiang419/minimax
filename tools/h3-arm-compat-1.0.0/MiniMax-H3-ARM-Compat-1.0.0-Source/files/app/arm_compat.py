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

import platform
import shutil
import sys
from pathlib import Path

COMPAT_NODE = "minimax_arm_compat"
COMPAT_NODE_SOURCE = Path("comfy_extensions") / COMPAT_NODE / "__init__.py"


def windows_arm_host() -> bool:
    """主机是否为 ARM64 Windows。

    x64 模拟进程里 ``PROCESSOR_ARCHITECTURE`` 和 GetNativeSystemInfo 都报
    AMD64，只有 platform.machine() 读注册表里的原生架构，能给出 ARM64。
    """
    return sys.platform == "win32" and platform.machine().lower() in {"arm64", "aarch64"}


def install_compat_node(root: Path, comfy_dir: Path) -> bool:
    """把注意力后端兼容节点放进 ComfyUI；后端快照更新后启动时会重新放回。"""
    if not windows_arm_host():
        return False
    source = root / COMPAT_NODE_SOURCE
    if not source.is_file():
        return False
    target = comfy_dir / "custom_nodes" / COMPAT_NODE / "__init__.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or target.read_bytes() != source.read_bytes():
        shutil.copy2(source, target)
    return True
