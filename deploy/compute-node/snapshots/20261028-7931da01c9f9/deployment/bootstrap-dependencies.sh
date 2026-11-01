#!/bin/bash
set -euo pipefail
cd /root/minimax-node
venv/bin/python -m pip install --no-cache-dir -r deployment/native-repair.txt
venv/bin/python -m pip install --no-cache-dir torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu130
venv/bin/python - <<'INNER'
from pathlib import Path
from app.linux_dependencies import prepare_linux_dependencies
prepare_linux_dependencies(Path('/root/minimax-node'),Path('/root/minimax-comfy'),emit=lambda n,m:print('DEPENDENCY',n,m,flush=True))
INNER
venv/bin/python -m pip install --no-cache-dir -r /root/minimax-comfy/requirements.txt
cd gateway-runtime
/usr/local/bin/npm ci --omit=dev --ignore-scripts --no-audit --no-fund --registry=https://registry.npmjs.org
echo BOOTSTRAP_DEPENDENCIES_COMPLETE
