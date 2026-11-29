#!/usr/bin/env bash
set -Eeuo pipefail
cd /root/minimax-workbench
export MINIMAX_PROJECT_ROOT="$PWD"
export MINIMAX_COMFY_DIR=/root/ComfyUI
export MINIMAX_COMFY_HOST=127.0.0.1
export MINIMAX_COMFY_PORT=6006
export MINIMAX_COMFY_INPUT_DIR=/root/ComfyUI/input
export MINIMAX_COMFY_OUTPUT_DIR=/root/ComfyUI/output
export MINIMAX_DIFFUSION_MODEL=minimax/minimax_h3_fl2va_pruned_int8_convrot.safetensors
export MINIMAX_REFERENCE_DIFFUSION_MODEL=minimax/minimax_h3_ref2va_pruned_int8_convrot.safetensors
export MINIMAX_TEXT_ENCODER_MODEL=qwen3vl_32b_minimax_h3_int8_convrot.safetensors
export MINIMAX_SAGE_ATTENTION_ENABLED=true
export MINIMAX_ACCELERATION_MODE=sage_attention
export MINIMAX_WEB_HOST=0.0.0.0
export MINIMAX_WEB_PORT=6008
exec /usr/local/miniconda3/envs/py312/bin/python -m uvicorn app.server:app --host 0.0.0.0 --port 6008
