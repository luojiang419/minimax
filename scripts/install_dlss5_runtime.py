"""从上游发布页安装工作台使用的 DLSS 5 本地运行时。"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from app.dlss5_vendor.paths import REQUIRED_RUNTIME_FILES
from app.dlss_upscale import ROOT, RUNTIME
from app.process_lock import InterProcessLock


RELEASE_URL = (
    "https://github.com/Merserk/dlss5-visual-enhancer/releases/download/v3.0/"
    "DLSS.5.Visual.Enhancer.v3.0.zip"
)
RELEASE_SHA256 = "6f0590d81677484f4ecdfaa5c44fc2a0e1a3835d33eefc59d656e6c3bcf35f6a"


def install(root: Path, archive: Path | None = None) -> Path:
    target = root / RUNTIME
    with InterProcessLock(target.with_name(target.name + ".install.lock"), 600):
        if all((target / name).is_file() for name in REQUIRED_RUNTIME_FILES):
            return target
        with tempfile.TemporaryDirectory(prefix=".dlss5-", dir=target.parent) as staging:
            directory = Path(staging)
            if archive is None:
                archive = directory / "runtime.zip"
                print(f"正在下载 DLSS 5 v3.0（约 467 MB）\n{RELEASE_URL}", flush=True)
                with urllib.request.urlopen(RELEASE_URL, timeout=60) as response, archive.open("wb") as stream:
                    shutil.copyfileobj(response, stream, length=1024 * 1024)
            with archive.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != RELEASE_SHA256:
                raise ValueError(f"DLSS 5 上游发布包 SHA-256 校验失败：{digest}")
            extracted = directory / "runtime"
            extracted.mkdir()
            with zipfile.ZipFile(archive) as bundle:
                for name in REQUIRED_RUNTIME_FILES:
                    with bundle.open(f"bin/runtime/{name}") as source, (extracted / name).open("wb") as stream:
                        shutil.copyfileobj(source, stream, length=1024 * 1024)
            if target.exists():
                # 修复被部分移除的安装，预先核验全部归档内容再逐个替换。
                for name in REQUIRED_RUNTIME_FILES:
                    (extracted / name).replace(target / name)
            else:
                extracted.replace(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="使用已下载的 v3.0 官方 ZIP，仍校验 SHA-256")
    args = parser.parse_args()
    print(f"DLSS 5 运行时就绪：{install(ROOT, args.archive)}")


if __name__ == "__main__":
    main()
