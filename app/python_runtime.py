"""本机解释器的目标架构，供各运行时的 win_amd64 依赖包校验共用。"""
from __future__ import annotations

import sys
import sysconfig


def windows_x64_python() -> bool:
    """当前解释器是否为 Windows x64 CPython。

    随工作台分发的是 x64 解释器；在 Windows on ARM 上它由系统模拟运行，
    解释器本身和它加载的 win_amd64 依赖包仍然是 x64。此时 platform.machine()
    报告的是 ARM64 主机，只能按解释器自己的平台标记判断。
    """
    return sys.platform == "win32" and sysconfig.get_platform() in {"win-amd64", "win-x86_64"}
