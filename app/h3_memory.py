"""工作台与克隆中心共用的显存检测和生成规格策略。"""
from __future__ import annotations

import os
import subprocess
from functools import lru_cache
from pathlib import Path

LOW_VRAM_GPU_LIMIT_GB = 16.5

SAGE_ATTENTION_CAPABILITIES = {(8, 0), (8, 6), (8, 7), (8, 9), (9, 0)}


@lru_cache(maxsize=1)
def gpu_compute_capability() -> tuple[int, int] | None:
    try:
        result = subprocess.run(['nvidia-smi', '--query-gpu=compute_cap', '--format=csv,noheader'],
                                capture_output=True, text=True, timeout=2, check=True,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        major, minor = result.stdout.splitlines()[0].strip().split('.')
        return int(major), int(minor)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def sage_attention_supported() -> bool:
    from .arm_compat import arm_compat_enabled
    if not arm_compat_enabled():
        return True
    # ARM 实机使用的 x64 SageAttention 轮子不含 sm_121 内核；未知设备选标准方案。
    return gpu_compute_capability() in SAGE_ATTENTION_CAPABILITIES


@lru_cache(maxsize=1)
def gpu_compute_capability() -> tuple[int, int] | None:
    try:
        result = subprocess.run(['nvidia-smi', '--query-gpu=compute_cap', '--format=csv,noheader'],
                                capture_output=True, text=True, timeout=2, check=True,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        major, minor = result.stdout.splitlines()[0].strip().split('.')
        return int(major), int(minor)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def sage_attention_supported() -> bool:
    # 当前运行时在 SM75 上选择的 Triton 内核编译失败，改用标准 Attention。
    return gpu_compute_capability() != (7, 5)


def low_ram_launch_args(gpu_memory_gb: float | None, system_memory_gb: float | None) -> list[str]:
    """小显存、32GB级内存使用磁盘流式卸载，避免锁页保留整套H3权重。

    不更改生成规格或采样步数；较大内存机器保留原来的锁页策略。
    """
    if (gpu_memory_gb is not None and system_memory_gb is not None
            and 0 < gpu_memory_gb <= 12.5 and 0 < system_memory_gb <= 40):
        return ["--disable-pinned-memory", "--fast-disk", "--async-offload", "2"]
    return []


def use_reference_streaming(request, workflow, gpu_memory_gb, acceleration) -> bool:
    """只给已验证的INT8三图四步规格保留Sage，其他请求继续走既有分块保护。"""
    if (not workflow or workflow.get('id') != 'h3-ref-turbo4-flow'
            or gpu_memory_gb is None or not 7.5 <= gpu_memory_gb <= LOW_VRAM_GPU_LIMIT_GB
            or acceleration not in {'sage_attention', 'turbo_8step_sage'}
            or request.mode != 'references' or request.steps != 4 or request.duration > 5
            or request.depth_control or request.reference_videos or request.reference_audios
            or not 1 <= len(request.reference_images) <= 3):
        return False
    from .h3_workflow import RESOLUTION_PRESETS
    width, height = RESOLUTION_PRESETS[request.resolution]
    if width * height > 864 * 480:
        return False
    settings = workflow.get('settings', {})
    if settings.get('director'):
        return False
    components = settings.get('components', {})
    expected = {'ref_model': 'minimax_h3_ref2va_pruned_int8_convrot.safetensors',
                'clip': 'qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
                'vae': 'minimax_h3_video_vae_fp16.safetensors',
                'audio_vae': 'minimax_h3_audio_vae_fp32.safetensors'}
    if any(Path(components.get(role, '')).name.lower() != name for role, name in expected.items()):
        return False
    loras = settings.get('loras', [])
    return (len(loras) == 1 and loras[0].get('strength') == 1
            and Path(loras[0].get('path', '')).name.lower()
            == 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors')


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
