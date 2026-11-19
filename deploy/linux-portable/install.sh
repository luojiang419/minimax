#!/usr/bin/env bash
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ${1-} != --help && ${1-} != -h && $EUID -ne 0 ]]; then
  printf '请使用 sudo bash "%s/install.sh" 运行安装。\n' "$here" >&2
  exit 1
fi
exec python3 "$here/install.py" "$@"
