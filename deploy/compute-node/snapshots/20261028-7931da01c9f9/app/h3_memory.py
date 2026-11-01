"""工作台与克隆中心共用的显存检测和生成规格策略。"""
from __future__ import annotations

import os
import subprocess

LOW_VRAM_GPU_LIMIT_GB = 16.5


def gpu_memory_total_gb() -> float | None:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        return float(result.stdout.splitlines()[0].strip()) / 1024
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def compatible_resolution(
    resolution: str, duration: float, gpu_memory_gb: float | None,
    *, verified_depth: bool = False,
) -> str:
    """保留既有调用接口，但显存策略不得改写用户选择的生成分辨率。

    总显存及像素帧数无法准确预测峰值；省显存由计算分块和缓存释放实现，
    显存不足时明确失败，由用户决定是否修改规格，不自动降档重试。
    """
    return resolution
