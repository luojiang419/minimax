#!/usr/bin/env bash
set -euo pipefail
export PATH="/root/miniconda3/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
exec bash /root/minimax-node/deployment/start-node.sh
