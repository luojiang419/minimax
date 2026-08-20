from __future__ import annotations

import json
import os
from pathlib import Path


def _string_env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


def _float_env(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _port_env(name: str, default: int) -> int:
    value = os.environ.get(name)
    try:
        port = int(value) if value and value.strip() else default
    except ValueError:
        return default
    return port if 1 <= port <= 65535 else default


def _path_env(name: str, default: Path) -> Path:
    return Path(_string_env(name, str(default))).expanduser().resolve()


ROOT_DIR = Path(__file__).resolve().parents[1]
VENDOR_DIR = ROOT_DIR / "vendor"
COMFY_DIR = _path_env("MINIMAX_COMFY_DIR", VENDOR_DIR / "ComfyUI")
WEB_DIR = ROOT_DIR / "web"
OUTPUT_DIR = ROOT_DIR / "outputs"
COMFY_OUTPUT_DIR = _path_env("MINIMAX_COMFY_OUTPUT_DIR", OUTPUT_DIR / "comfy")
WEB_OUTPUT_DIR = OUTPUT_DIR / "web"
WORK_LIBRARY_FILE = OUTPUT_DIR / "works.json"
LOG_DIR = ROOT_DIR / "logs"
COMFY_INPUT_DIR = _path_env("MINIMAX_COMFY_INPUT_DIR", COMFY_DIR / "input")
CONTROL_PANEL_SETTINGS_FILE = ROOT_DIR / "config" / "control-panel-settings.json"

COMFY_HOST = _string_env("MINIMAX_COMFY_HOST", "127.0.0.1")
COMFY_PORT = _port_env("MINIMAX_COMFY_PORT", 8188)
WEB_HOST = _string_env("MINIMAX_WEB_HOST", "127.0.0.1")
WEB_PORT = _port_env("MINIMAX_WEB_PORT", 7860)

HF_ENDPOINT = "https://hf-mirror.com"
PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
COMFY_VRAM_HEADROOM_GB = max(0.0, _float_env("COMFY_VRAM_HEADROOM_GB", 1.0))

DIFFUSION_MODEL = _string_env(
    "MINIMAX_DIFFUSION_MODEL", "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
)
TEXT_ENCODER_MODEL = _string_env(
    "MINIMAX_TEXT_ENCODER_MODEL", "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
)
VIDEO_VAE_MODEL = _string_env(
    "MINIMAX_VIDEO_VAE_MODEL", "minimax_h3_video_vae_fp16.safetensors"
)
AUDIO_VAE_MODEL = _string_env(
    "MINIMAX_AUDIO_VAE_MODEL", "minimax_h3_audio_vae_fp32.safetensors"
)
SAGE_ATTENTION_NODE_CLASS = "PathchSageAttentionKJ"


def sage_attention_enabled(settings_file: Path | None = None) -> bool:
    override = os.environ.get("MINIMAX_SAGE_ATTENTION_ENABLED")
    if override and override.strip():
        normalized = override.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    path = settings_file or CONTROL_PANEL_SETTINGS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    value = data.get("sage_attention_enabled", True)
    return value if isinstance(value, bool) else True
