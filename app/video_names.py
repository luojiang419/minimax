"""本地和云端共用的视频序号，兼容历史 LWai 文件名。"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime
from pathlib import Path

_UPSCALE_SUFFIX = r"(?:-dlss5?-[0-9]+(?:\.[0-9]{1,2})?x|(?:-topaz-[a-z0-9-]+|-vosr2|-seedvr2)?-2x)"
_UPSCALED = re.compile(_UPSCALE_SUFFIX + r"$", re.IGNORECASE)
_NAME = re.compile(
    rf"^(?:H3-\d{{8}}-\d{{6}}-(\d+)(?:-cloud)?|(?:(?:本地H3|优云H3)-)?(\d+)-LWai-\d{{8}}-\d{{6}})"
    rf"{_UPSCALE_SUFFIX}?\.mp4$", re.IGNORECASE,
)


def is_upscale_transfer_file(name: str) -> bool:
    return re.fullmatch(r'lan-upscale-input-[0-9a-f]{64}(?:-[^/]*)?\.mp4', name, re.IGNORECASE) is not None


def upscaled_source_stem(stem: str) -> str | None:
    match = _UPSCALED.search(stem)
    return stem[:match.start()] if match else None


def _next_number(directory: Path) -> int:
    counter = directory / ".lwai-sequence"
    try:
        previous = int(counter.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        previous = 0
    existing = max((int(match.group(1) or match.group(2)) for path in directory.iterdir()
                    if (match := _NAME.fullmatch(path.name))), default=0)
    number = max(previous, existing) + 1
    temporary = directory / f".lwai-sequence.{os.getpid()}.tmp"
    temporary.write_text(str(number), encoding="ascii")
    temporary.replace(counter)
    return number


def reserve_video_name(directory: Path, *, now: datetime | None = None) -> str:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / ".lwai-sequence.lock"
    deadline = time.monotonic() + 15
    while True:
        try:
            with lock.open("x", encoding="ascii") as stream:
                stream.write(str(os.getpid()))
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 30:
                    lock.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError("视频序号正在被其他任务占用")
            time.sleep(0.05)
    try:
        number = _next_number(directory)
    finally:
        lock.unlink(missing_ok=True)
    return f"{video_date_prefix(now or datetime.now())}-{number:03d}.mp4"


def video_date_prefix(moment: datetime) -> str:
    return f"H3-{moment:%Y%m%d-%H%M%S}"


def promote_generated_video(source: Path, directory: Path) -> Path:
    source = Path(source)
    if not source.is_file():
        raise FileNotFoundError(source)
    if source.suffix.lower() != ".mp4":
        raise ValueError("H3 输出不是 MP4，不能按视频规范归档")
    target = Path(directory) / reserve_video_name(directory)
    if source.resolve() == target.resolve():
        return target
    source.replace(target)
    return target
