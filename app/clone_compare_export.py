"""Export a synchronized side-by-side clone comparison as an MP4."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
import os
import re
import subprocess
from pathlib import Path
from uuid import uuid4


def _video_info(ffprobe: Path, video: Path) -> tuple[int, int, float]:
    result = subprocess.run(
        [str(ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,duration:stream_side_data=rotation:format=duration", "-of", "json", str(video)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"无法读取视频：{video.name}")
    data = json.loads(result.stdout)
    stream = (data.get("streams") or [{}])[0]
    width, height = int(stream.get("width") or 0), int(stream.get("height") or 0)
    rotation = next((item["rotation"] for item in stream.get("side_data_list", []) if "rotation" in item), 0)
    if abs(rotation) % 180 == 90:
        width, height = height, width
    duration = float(stream.get("duration") or data.get("format", {}).get("duration") or 0)
    if width <= 0 or height <= 0 or duration <= 0:
        raise RuntimeError(f"视频尺寸或时长无效：{video.name}")
    return width, height, duration


def _font_path() -> Path:
    candidates = [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise RuntimeError("未找到可用于中文标签的字体")


@dataclass(frozen=True)
class ComparisonView:
    scale: float = 1
    x: float = 0
    y: float = 0
    aspect: float | None = None

    def __post_init__(self):
        limit = (self.scale - 1) / 2
        if not (1 <= self.scale <= 8 and abs(self.x) <= limit and abs(self.y) <= limit
                and (self.aspect is None or .05 <= self.aspect <= 10)):
            raise ValueError("对比缩放参数无效")

    @classmethod
    def from_request(cls, values: dict | None) -> ComparisonView:
        if values is None:
            return cls()
        if not isinstance(values, dict):
            raise ValueError("对比缩放参数无效")
        try:
            return cls(**values)
        except (TypeError, OverflowError) as error:
            raise ValueError("对比缩放参数无效") from error


UPSCALE_SCHEMES = {
    "dlss5": "DLSS 5", "dlss": "DLSS", "seedvr2": "SeedVR2", "vosr2": "VOSR 2.0",
    "topaz": "Topaz Video", "moody_fps": "Moody + RIFE", "realesrgan": "Real-ESRGAN",
}


def _upscale_scheme(path: Path) -> str:
    name = path.name.lower()
    tagged = re.search(r"-(dlss5?|seedvr2|vosr2)-[\d.]+x\.mp4$", name)
    if tagged:
        return tagged[1]
    if re.search(r"-topaz-[a-z\d-]+-2x\.mp4$", name):
        return "topaz"
    if re.search(r"-moody-[\d.]+x-\d+fps-s[\d.]+\.mp4$", name):
        return "moody_fps"
    return "realesrgan" if name.endswith("-2x.mp4") else ""


def _labels_filter(panel_width: int, panel_height: int, upscale_only: bool, upscaled: bool, scheme: str) -> str:
    # A filter graph has two escaping layers; drive letters need both backslashes.
    font = str(_font_path()).replace("\\", "/").replace(":", r"\\:")
    left = "原片 · 未超分" if upscale_only else "源视频"
    right = "生成视频"
    if upscaled:
        right += " · 超分"
        if scheme:
            right += f" · {UPSCALE_SCHEMES[scheme]}"
    size = min(max(18, min(36, round(panel_height * .045))), max(8, (panel_width - 30) // max(len(right), 4)))
    common = f"fontfile={font}:fontcolor=white:fontsize={size}:box=1:boxcolor=black@0.7:boxborderw=8:y=20"
    return (
        "drawbox=x=iw/2-1:y=0:w=2:h=ih:color=white@0.75:t=fill,"
        f"drawtext={common}:text={left}:x=w/2-text_w-20,"
        f"drawtext={common}:text={right}:x=w/2+20"
    )


def _even(value: float) -> int:
    return round(value / 2) * 2


def _axis_crop(source_size: int, fitted_size: float, panel_size: int, offset: float) -> tuple[int, int, int, int]:
    start = (panel_size - fitted_size) / 2 + offset * panel_size
    end = start + fitted_size
    visible_start = max(0, _even(start))
    visible_end = min(panel_size, _even(end))
    crop_start = max(0, _even((visible_start - start) / fitted_size * source_size))
    crop_end = min(source_size // 2 * 2, _even((visible_end - start) / fitted_size * source_size))
    return crop_start, crop_end - crop_start, visible_start, visible_end - visible_start


def _panel_filter(width: int, height: int, panel_width: int, panel_height: int, view: ComparisonView) -> str:
    if view.scale == 1:
        return (
            f"fps=24,scale={panel_width}:{panel_height}:force_original_aspect_ratio=decrease,"
            f"pad={panel_width}:{panel_height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        )
    factor = min(panel_width / width, panel_height / height) * view.scale
    x, crop_width, left, visible_width = _axis_crop(width, width * factor, panel_width, view.x)
    y, crop_height, top, visible_height = _axis_crop(height, height * factor, panel_height, view.y)
    if min(crop_width, crop_height, visible_width, visible_height) < 2:
        return f"fps=24,scale={panel_width}:{panel_height},drawbox=color=black:t=fill,setsar=1"
    # 先裁切原始像素，避免高倍率时先缩小细节，或生成大面积看不见的中间画面。
    return (
        f"fps=24,crop={crop_width}:{crop_height}:{x}:{y},scale={visible_width}:{visible_height},"
        f"pad={panel_width}:{panel_height}:{left}:{top},setsar=1"
    )


def export_comparison(source: Path, generated: Path, destination: Path,
                      ffmpeg: Path, ffprobe: Path, *, view: ComparisonView = ComparisonView(),
                      upscale_only: bool = False, upscaled: bool = False, upscale_scheme: str | None = None) -> Path:
    if not source.is_file() or not generated.is_file():
        raise FileNotFoundError("原参考视频或克隆视频文件不存在")
    if destination.suffix.lower() != ".mp4" or not destination.parent.is_dir():
        raise ValueError("请选择有效的 MP4 保存路径")
    width, height, duration = _video_info(ffprobe, generated)
    aspect = (view.aspect if view.scale > 1 else None) or width / height
    panel_width = min(width, 960, max(160, math.floor(1080 * aspect))) if view.scale > 1 else min(width, 960)
    panel_width -= panel_width % 2
    panel_height = min(round(panel_width / aspect), 1080)
    panel_height -= panel_height % 2
    if panel_width < 2 or panel_height < 2:
        raise RuntimeError("克隆视频尺寸过小")
    temporary = destination.with_name(f".{destination.stem}-{uuid4().hex}.tmp.mp4")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    source_width, source_height = (width, height)
    if view.scale > 1:
        source_width, source_height, _ = _video_info(ffprobe, source)
    left = _panel_filter(source_width, source_height, panel_width, panel_height, view)
    right = _panel_filter(width, height, panel_width, panel_height, view)
    upscaled = upscaled or upscale_only
    scheme = upscale_scheme if isinstance(upscale_scheme, str) and upscale_scheme in UPSCALE_SCHEMES else _upscale_scheme(generated)
    labels = _labels_filter(panel_width, panel_height, upscale_only, upscaled, scheme)
    graph = (
        f"[0:v]{left},tpad=stop_mode=clone:stop_duration=120,"
        f"trim=duration={duration:.3f},setpts=PTS-STARTPTS[left];"
        f"[1:v]{right},trim=duration={duration:.3f},setpts=PTS-STARTPTS[right];"
        f"[left][right]hstack=inputs=2,{labels},format=yuv420p[out]"
    )
    command = [str(ffmpeg), "-v", "error", "-y", "-i", str(source), "-i", str(generated),
               "-filter_complex", graph, "-map", "[out]", "-map", "1:a?", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac",
               "-b:a", "160k", "-movflags", "+faststart", "-t", f"{duration:.3f}", str(temporary)]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=1800,
                                creationflags=flags)
        if result.returncode or not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError(result.stderr.strip()[-1000:] or "对比视频合成失败")
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("source", "generated", "destination", "ffmpeg", "ffprobe"):
        parser.add_argument(argument, type=Path)
    parser.add_argument("--view", type=json.loads)
    parser.add_argument("--upscale-only", action="store_true")
    parser.add_argument("--upscaled", action="store_true")
    parser.add_argument("--upscale-scheme", choices=UPSCALE_SCHEMES)
    args = parser.parse_args()
    export_comparison(args.source, args.generated, args.destination, args.ffmpeg, args.ffprobe,
                      view=ComparisonView.from_request(args.view), upscale_only=args.upscale_only,
                      upscaled=args.upscaled, upscale_scheme=args.upscale_scheme)
