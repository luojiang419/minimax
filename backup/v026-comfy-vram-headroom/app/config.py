from __future__ import annotations

import os
from pathlib import Path


def _float_env(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    try:
        return float(value)
    except ValueError:
        return default


ROOT_DIR = Path(__file__).resolve().parents[1]
VENDOR_DIR = ROOT_DIR / "vendor"
COMFY_DIR = VENDOR_DIR / "ComfyUI"
WEB_DIR = ROOT_DIR / "web"
OUTPUT_DIR = ROOT_DIR / "outputs"
COMFY_OUTPUT_DIR = OUTPUT_DIR / "comfy"
WEB_OUTPUT_DIR = OUTPUT_DIR / "web"
WORK_LIBRARY_FILE = OUTPUT_DIR / "works.json"
LOG_DIR = ROOT_DIR / "logs"
COMFY_INPUT_DIR = COMFY_DIR / "input"

COMFY_HOST = "127.0.0.1"
COMFY_PORT = 8188
WEB_HOST = "127.0.0.1"
WEB_PORT = 7860

HF_ENDPOINT = "https://hf-mirror.com"
PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
COMFY_VRAM_HEADROOM_GB = max(0.0, _float_env("COMFY_VRAM_HEADROOM_GB", 1.0))

DIFFUSION_MODEL = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
TEXT_ENCODER_MODEL = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
VIDEO_VAE_MODEL = "minimax_h3_video_vae_fp16.safetensors"
AUDIO_VAE_MODEL = "minimax_h3_audio_vae_fp32.safetensors"
