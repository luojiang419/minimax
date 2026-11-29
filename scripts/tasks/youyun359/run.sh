#!/usr/bin/env bash
# 沿用当前镜像的 CUDA/Python 库顺序，不安装或覆盖现有环境。
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd -P)"
PYTHON=/usr/local/miniconda3/envs/py312/bin/python
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6
export LD_LIBRARY_PATH=/usr/local/miniconda3/envs/py312/lib/python3.12/site-packages/nvidia/cu13/lib:/usr/lib/x86_64-linux-gnu:/usr/local/miniconda3/envs/py312/lib
cd "$ROOT"
exec "$PYTHON" "$ROOT/scripts/tasks/youyun359/validate_server.py" "$@"
