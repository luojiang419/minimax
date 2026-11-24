"""按需补齐工作台 DLSS 5 运行时，复用已校验的本地组件。"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from .clone_depth_runtime import check_canceled, download_verified, find_tool, matches
from .dlss5_vendor.paths import REQUIRED_RUNTIME_FILES, RuntimeLayout
from .process_lock import InterProcessLock


MANIFEST = Path("scripts/dlss5-runtime.json")
RUNTIME = Path("runtime/dlss5-v3.0")
MEDIA_FILES = ("ffmpeg.exe", "ffprobe.exe")
LICENSE_FILES = ("Merserk-MIT.txt", "ReShade-BSD-3-Clause.txt", "Upstream-BINARIES.md",
                 "FFmpeg-GPL.txt", "FFmpeg-build-readme.txt", "THIRD_PARTY_NOTICES.md")


def load_manifest(root: Path) -> dict:
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    files = manifest["files"]
    archive = manifest["archive"]
    if (manifest["schema"] != 1 or manifest["version"] != RUNTIME.name
            or set(files) != set(REQUIRED_RUNTIME_FILES + MEDIA_FILES)
            or not re.fullmatch(r"[\w.-]+\.zip", archive["filename"])
            or manifest["distribution"] != "modelscope"
            or not archive["urls"]):
        raise ValueError("DLSS 5 运行时清单不完整")
    for spec in [archive, *files.values()]:
        if (type(spec["size"]) is not int or spec["size"] <= 0
                or not re.fullmatch(r"[0-9a-f]{64}", spec["sha256"])):
            raise ValueError("DLSS 5 运行时清单大小或 SHA-256 无效")
    for url in archive["urls"]:
        address = urlsplit(url)
        if address.scheme != "https" or address.netloc != "modelscope.cn":
            raise ValueError("DLSS 5 运行时下载来源无效")
    return manifest


def runtime_directory(root: Path) -> Path:
    override = os.environ.get("DLSS5_RUNTIME_DIR")
    return (Path(override).expanduser() if override else root / RUNTIME).resolve()


def check_host() -> dict:
    if os.name != "nt":
        raise RuntimeError("DLSS 5 视频超分需要 Windows 和 NVIDIA RTX 30/40/50 系列显卡")
    try:
        from .dlss5_vendor.motion import cv2
    except ImportError as error:
        raise RuntimeError("DLSS 5 需要工作台 Python 运行环境中的 NumPy 和 OpenCV") from error
    if not hasattr(cv2, "DISOpticalFlow_create"):
        raise RuntimeError("工作台的 OpenCV 缺少 DLSS 5 所需的 DIS 光流支持")
    from .dlss5_vendor.diagnostics import detect_gpu

    return detect_gpu()


def find_media_tools(root: Path) -> tuple[str | None, str | None]:
    ffmpeg, ffprobe = find_tool(root, "ffmpeg"), find_tool(root, "ffprobe")
    if ffmpeg and ffprobe:
        return ffmpeg, ffprobe
    bundled = tuple(root / RUNTIME / name for name in MEDIA_FILES)
    if all(path.is_file() for path in bundled):
        return str(bundled[0]), str(bundled[1])
    return None, None


def _required_files(root: Path) -> tuple[str, ...]:
    external_tools = all(find_tool(root, name) for name in ("ffmpeg", "ffprobe"))
    return REQUIRED_RUNTIME_FILES if external_tools else REQUIRED_RUNTIME_FILES + MEDIA_FILES


def _archive_member(name: str) -> str:
    directory = "bin/ffmpeg/bin" if name in MEDIA_FILES else "bin/runtime"
    return f"{directory}/{name}"


def install_runtime(root: Path, archive: Path | None = None, *, emit=lambda *_: None,
                    canceled=lambda: False) -> Path:
    manifest = load_manifest(root)
    target = root / RUNTIME
    with InterProcessLock(target / ".install.lock", 3600, lambda: check_canceled(canceled)):
        names = _required_files(root)
        specs = manifest["files"]
        missing = [name for name in names if not matches(target / name, specs[name], canceled)]
        if not missing:
            return target
        bundle = manifest["archive"]
        downloaded = archive is None
        if downloaded:
            emit(0, "首次使用 DLSS 5，正在补齐并校验原生运行时")
            archive = download_verified(
                bundle["urls"], target / bundle["filename"], bundle,
                lambda progress, message: emit(min(93, progress), message.replace("魔搭下载 ", "魔塔下载 DLSS 5 · ")),
                canceled,
            )
        elif not (matches(archive, bundle, canceled, verify_hash=True)
                  or manifest.get("upstream_archive")
                  and matches(archive, manifest["upstream_archive"], canceled, verify_hash=True)):
            raise ValueError("DLSS 5 上游发布包大小或 SHA-256 校验失败")
        emit(94, "正在解包并校验 DLSS 5 组件")
        with tempfile.TemporaryDirectory(prefix=".extract-", dir=target) as staging:
            directory = Path(staging)
            with zipfile.ZipFile(archive) as release:
                for name in missing:
                    check_canceled(canceled)
                    item = release.getinfo(_archive_member(name))
                    if item.file_size != specs[name]["size"]:
                        raise ValueError(f"DLSS 5 组件尺寸校验失败：{name}")
                    with release.open(item) as source, (directory / name).open("wb") as destination:
                        shutil.copyfileobj(source, destination, length=1024 * 1024)
                    if not matches(directory / name, specs[name], canceled, verify_hash=True):
                        raise ValueError(f"DLSS 5 组件 SHA-256 校验失败：{name}")
                notices = [name for name in LICENSE_FILES if f"licenses/{name}" in release.namelist()]
                for name in notices:
                    with release.open(f"licenses/{name}") as source, (directory / name).open("wb") as destination:
                        shutil.copyfileobj(source, destination, length=1024 * 1024)
            # 等待现有渲染释放本地文件。已通过校验的组件可在下一次重试时复用。
            with InterProcessLock(target / ".minimax-render.lock", 3600, lambda: check_canceled(canceled)):
                for name in missing + notices:
                    (directory / name).replace(target / name)
        if downloaded:
            archive.unlink(missing_ok=True)
        emit(100, "DLSS 5 运行时校验完成")
        return target


def prepare_runtime(root: Path, *, emit=lambda *_: None, canceled=lambda: False) -> None:
    from .dlss5_vendor.diagnostics import ensure_supported

    check_host()
    if os.environ.get("DLSS5_RUNTIME_DIR"):
        layout = RuntimeLayout(runtime_directory(root)).validate()
        if not all(find_media_tools(root)):
            install_runtime(root, emit=emit, canceled=canceled)
    else:
        layout = RuntimeLayout(install_runtime(root, emit=emit, canceled=canceled))
    ensure_supported(layout)
