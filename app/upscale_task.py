"""按需对已保存的视频做 2× 超分，始终保留原片。"""

from __future__ import annotations

import argparse
from pathlib import Path

from .clone_aux_runtime import prepare_auxiliary
from .config import ROOT_DIR


def upscale_saved_video(source_name: str, *, root: Path = ROOT_DIR) -> Path:
    if Path(source_name).name != source_name or not source_name.lower().endswith(".mp4"):
        raise ValueError("仅支持输出目录中的 MP4 原片")
    source = root / "outputs" / "web" / source_name
    if not source.is_file():
        raise FileNotFoundError(f"原片不存在：{source_name}")
    if source.stem.endswith("-2x"):
        raise ValueError("不能重复超分已处理的视频")
    target = source.with_name(f"{source.stem}-2x.mp4")
    if target.is_file() and target.stat().st_size > 0:
        return target
    temporary = source.with_name(f"{source.stem}-2x.partial.mp4")
    temporary.unlink(missing_ok=True)
    prepare_auxiliary(root, upscale=True, emit=lambda percent, message: print(f"{percent}% {message}", flush=True))
    from .clone_worker import upscale

    try:
        upscale({"source": str(source), "output": str(temporary)})
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError("超分未生成可用视频")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source_name")
    args = parser.parse_args()
    print(upscale_saved_video(args.source_name), flush=True)


if __name__ == "__main__":
    main()
