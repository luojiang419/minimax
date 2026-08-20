#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"

discover_comfy_dir() {
    if [[ -n "${MINIMAX_COMFY_DIR:-}" && -f "$MINIMAX_COMFY_DIR/main.py" ]]; then
        printf '%s\n' "$MINIMAX_COMFY_DIR"
        return
    fi

    local pid cwd candidate
    while read -r pid; do
        cwd="$(readlink -f "/proc/$pid/cwd" 2>/dev/null || true)"
        if [[ -n "$cwd" && -f "$cwd/main.py" ]]; then
            printf '%s\n' "$cwd"
            return
        fi
    done < <(pgrep -f 'python.*main\.py' 2>/dev/null || true)

    for candidate in \
        /workspace/minimax-h3-comfyui/ComfyUI \
        /workspace/ComfyUI \
        /root/ComfyUI; do
        if [[ -f "$candidate/main.py" ]]; then
            printf '%s\n' "$candidate"
            return
        fi
    done

    candidate="$(find /workspace /root -maxdepth 5 -type f -name main.py 2>/dev/null \
        | grep -Ei '/ComfyUI/main\.py$' | head -n 1 || true)"
    [[ -n "$candidate" ]] && dirname "$candidate"
}

COMFY_DIR="$(discover_comfy_dir)"
[[ -n "$COMFY_DIR" && -f "$COMFY_DIR/main.py" ]] || {
    printf '未自动识别到 ComfyUI/main.py\n' >&2
    exit 1
}

COMFY_ROOT="$(dirname "$COMFY_DIR")"
PYTHON="${MINIMAX_PYTHON:-$COMFY_ROOT/myenv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
    PYTHON="$(command -v python3)"
fi

TEXT_ENCODER="qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
if [[ ! -f "$COMFY_DIR/models/text_encoders/$TEXT_ENCODER" ]]; then
    TEXT_ENCODER="qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
fi

SAGE_ATTENTION_ENABLED=false
if "$PYTHON" - <<'PY' >/dev/null 2>&1
import json
import urllib.request

with urllib.request.urlopen("http://127.0.0.1:8188/object_info", timeout=5) as response:
    nodes = json.load(response)
raise SystemExit(0 if "PathchSageAttentionKJ" in nodes else 1)
PY
then
    SAGE_ATTENTION_ENABLED=true
fi

HIGH_RESOLUTION_PRESETS=false
if command -v nvidia-smi >/dev/null 2>&1; then
    GPU_MEMORY_MB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null \
        | head -n 1 | tr -d '[:space:]')"
    if [[ "$GPU_MEMORY_MB" =~ ^[0-9]+$ ]] && ((GPU_MEMORY_MB >= 40000)); then
        HIGH_RESOLUTION_PRESETS=true
    fi
fi

export MINIMAX_COMFY_DIR="$COMFY_DIR"
export MINIMAX_COMFY_INPUT_DIR="${MINIMAX_COMFY_INPUT_DIR:-$COMFY_DIR/input}"
export MINIMAX_COMFY_OUTPUT_DIR="${MINIMAX_COMFY_OUTPUT_DIR:-$COMFY_DIR/output}"
export MINIMAX_COMFY_HOST="${MINIMAX_COMFY_HOST:-127.0.0.1}"
export MINIMAX_COMFY_PORT="${MINIMAX_COMFY_PORT:-8188}"
export MINIMAX_WEB_HOST="${MINIMAX_WEB_HOST:-0.0.0.0}"
export MINIMAX_WEB_PORT="${MINIMAX_WEB_PORT:-7860}"
export MINIMAX_TEXT_ENCODER_MODEL="${MINIMAX_TEXT_ENCODER_MODEL:-$TEXT_ENCODER}"
export MINIMAX_SAGE_ATTENTION_ENABLED="${MINIMAX_SAGE_ATTENTION_ENABLED:-$SAGE_ATTENTION_ENABLED}"
export MINIMAX_HIGH_RESOLUTION_PRESETS="${MINIMAX_HIGH_RESOLUTION_PRESETS:-$HIGH_RESOLUTION_PRESETS}"

cd "$ROOT_DIR"
exec "$PYTHON" -m app.server
