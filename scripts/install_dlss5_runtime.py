"""手动导入或修复工作台的 DLSS 5 本地运行时。"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.dlss5_runtime import install_runtime


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="使用已下载的上游 ZIP，仍验证大小和 SHA-256")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    target = install_runtime(root, args.archive, emit=lambda percent, message: print(f"{percent}% {message}", flush=True))
    print(f"DLSS 5 运行时就绪：{target}")


if __name__ == "__main__":
    main()
