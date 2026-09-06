from __future__ import annotations

import json
import math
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
JOB_DATABASE_FILE = _path_env("MINIMAX_JOB_DATABASE_FILE", OUTPUT_DIR / "jobs.sqlite3")
LOG_DIR = ROOT_DIR / "logs"
RUNTIME_DIR = OUTPUT_DIR / "runtime"
COMFY_INPUT_DIR = _path_env("MINIMAX_COMFY_INPUT_DIR", COMFY_DIR / "input")
CONTROL_PANEL_SETTINGS_FILE = ROOT_DIR / "config" / "control-panel-settings.json"

COMFY_HOST = _string_env("MINIMAX_COMFY_HOST", "127.0.0.1")
COMFY_PORT = _port_env("MINIMAX_COMFY_PORT", 8188)
WEB_HOST = _string_env("MINIMAX_WEB_HOST", "127.0.0.1")
WEB_PORT = _port_env("MINIMAX_WEB_PORT", 7860)

HF_ENDPOINT = "https://hf-mirror.com"
PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
DEFAULT_COMFY_VRAM_HEADROOM_GB = 2.0
DEFAULT_COMFY_VRAM_RESERVE_GB = 2.0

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
UNBOUNDED_SCHEDULER_NODE_CLASS = "MiniMaxUnboundedBasicScheduler"
TURBO_LORA_NODE_CLASS = "LoraLoaderModelOnly"
TURBO_LORA_MODEL = _string_env(
    "MINIMAX_TURBO_LORA_MODEL",
    "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
)
ACCELERATION_MODES = ("standard", "sage_attention", "turbo_8step", "turbo_8step_sage")
DEFAULT_ACCELERATION_MODE = "sage_attention"


def comfy_vram_headroom_gb(settings_file: Path | None = None) -> float:
    """Backward-compatible alias for the control-panel VRAM reserve setting."""
    return comfy_vram_reserve_gb(settings_file)


def comfy_vram_reserve_gb(settings_file: Path | None = None) -> float:
    """Return the VRAM budget reserved for the OS and other applications.

    The old setting/environment names are accepted so existing installations
    keep their value after upgrading, but the value is now consumed as
    ComfyUI's ``--reserve-vram`` budget rather than DynamicVRAM headroom.
    """
    override = os.environ.get("COMFY_VRAM_RESERVE_GB")
    if not override or not override.strip():
        override = os.environ.get("COMFY_VRAM_HEADROOM_GB")
    if override and override.strip():
        try:
            value = float(override)
        except ValueError:
            return DEFAULT_COMFY_VRAM_RESERVE_GB
        return value if math.isfinite(value) and 0.0 <= value <= 8.0 else DEFAULT_COMFY_VRAM_RESERVE_GB

    path = settings_file or CONTROL_PANEL_SETTINGS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_COMFY_VRAM_RESERVE_GB
    value = data.get("vram_reserve_gb", data.get("vram_headroom_gb", DEFAULT_COMFY_VRAM_RESERVE_GB))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return DEFAULT_COMFY_VRAM_RESERVE_GB
    value = float(value)
    return value if math.isfinite(value) and 0.0 <= value <= 8.0 else DEFAULT_COMFY_VRAM_RESERVE_GB


def acceleration_mode(settings_file: Path | None = None) -> str:
    override = os.environ.get("MINIMAX_ACCELERATION_MODE")
    if override and override.strip().lower() in ACCELERATION_MODES:
        return override.strip().lower()

    legacy_override = os.environ.get("MINIMAX_SAGE_ATTENTION_ENABLED")
    if legacy_override and legacy_override.strip():
        normalized = legacy_override.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return "sage_attention"
        if normalized in {"0", "false", "no", "off"}:
            return "standard"

    path = settings_file or CONTROL_PANEL_SETTINGS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = None
    if isinstance(data, dict):
        value = data.get("acceleration_mode")
        if isinstance(value, str) and value in ACCELERATION_MODES:
            return value
    if not isinstance(data, dict):
        return DEFAULT_ACCELERATION_MODE
    legacy_value = data.get("sage_attention_enabled", True)
    return "sage_attention" if legacy_value is not False else "standard"


def sage_attention_enabled(settings_file: Path | None = None) -> bool:
    """Backward-compatible boolean view of the selected acceleration mode."""
    return acceleration_mode(settings_file) in {"sage_attention", "turbo_8step_sage"}
