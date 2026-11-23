"""通过独立 D3D11 进程对普通视频执行 NVIDIA NGX DLSS SR。"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path

from .clone_depth_runtime import FLAGS, find_tool
from .upscale_settings import DLSS_DEFAULT_SCALE, dlss_scale_percent
from .worker_lifetime import WorkerLifetime

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path("runtime/dlss")


def _backend(root: Path) -> Path:
    if os.name != "nt":
        raise RuntimeError("DLSS 视频超分需要 Windows 和支持 DLSS 的 NVIDIA RTX 显卡")
    worker = root / RUNTIME / "minimax-dlss.exe"
    if not worker.is_file() or not worker.with_name("nvngx_dlss.dll").is_file():
        raise RuntimeError("缺少 DLSS 本地组件，请运行 scripts/build_dlss_worker.ps1")
    return worker


def inspect_dlss(root: Path) -> dict:
    try:
        worker = _backend(root)
        if not all(find_tool(root, name) for name in ("ffmpeg", "ffprobe")):
            raise RuntimeError("DLSS 视频超分需要 FFmpeg 和 FFprobe")
        return {"installed": True, "message": "DLSS 本地组件已安装，处理时检查 GPU 和驱动"}
    except RuntimeError as error:
        return {"installed": False, "message": str(error)}


def _media_info(ffprobe: str, source: Path) -> dict:
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_streams", "-of", "json", str(source)],
        capture_output=True, check=True, creationflags=FLAGS,
    )
    streams = json.loads(result.stdout)["streams"]
    video = next((item for item in streams if item["codec_type"] == "video"), None)
    if not video:
        raise ValueError("原片没有可用的视频轨道")
    return video


def _frame_rate(ffprobe: str, source: Path, video: dict) -> tuple[Fraction, int]:
    rate = Fraction(video["r_frame_rate"]) if video["r_frame_rate"] != "0/0" else Fraction(0)
    if rate <= 0:
        raise ValueError("无法确定原片帧率")
    interval = 1 / (rate * Fraction(video["time_base"]))
    frame_count = 0
    first = None
    # MP4 的时基可能对有理帧率取整，允许相差一个时基单位。
    with subprocess.Popen(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_frames",
         "-show_entries", "frame=best_effort_timestamp", "-of", "compact=p=0:nk=0", str(source)],
        stdout=subprocess.PIPE, text=True, encoding="utf-8", creationflags=FLAGS,
    ) as probe:
        try:
            for line in probe.stdout:
                value = line.strip().split("|", 1)[0]
                if not value.startswith("best_effort_timestamp="):
                    continue
                stamp = int(value.split("=", 1)[1])
                if first is None:
                    first = stamp
                if abs(stamp - first - frame_count * interval) > 1:
                    raise ValueError("DLSS 当前支持固定帧率视频，原片为可变帧率")
                frame_count += 1
        except BaseException:
            if probe.poll() is None:
                probe.kill()
            raise
        if probe.wait() or not frame_count:
            raise RuntimeError("无法读取原片帧时间戳")
    return rate, frame_count


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.kill()
    process.wait()
    if process.stdout:
        process.stdout.close()


def _spawn(stack: ExitStack, args: list, **kwargs) -> subprocess.Popen:
    process = subprocess.Popen(args, creationflags=FLAGS, **kwargs)
    stack.callback(_stop, process)
    return process


def run_dlss_upscale(source: Path, target: Path, emit=lambda *_: None, *, root: Path = ROOT,
                     scale: float = DLSS_DEFAULT_SCALE) -> dict:
    percent = dlss_scale_percent(scale)
    worker = _backend(root)
    ffmpeg, ffprobe = find_tool(root, "ffmpeg"), find_tool(root, "ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("DLSS 视频超分需要 FFmpeg 和 FFprobe")
    source, target = source.resolve(strict=True), target.resolve()
    if source == target:
        raise ValueError("DLSS 输出不能覆盖原片")
    video = _media_info(ffprobe, source)
    if video.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
        raise ValueError("DLSS 当前支持 SDR 视频，原片为 HDR")
    width, height = video["width"], video["height"]
    sar = video.get("sample_aspect_ratio", "1:1").replace(":", "/")
    rotation = next((item["rotation"] for item in video.get("side_data_list", ()) if "rotation" in item), 0)
    if abs(rotation) == 90:
        width, height = height, width
        sar = "/".join(reversed(sar.split("/")))
    if not (16 <= width <= 4096 and 16 <= height <= 4096):
        raise ValueError("DLSS 支持宽高在 16 到 4096 像素之间的原片")
    # H.264 的 yuv420p 输出需要偶数宽高，四舍五入到最近的偶数像素。
    output_width, output_height = (2 * ((dimension * percent + 100) // 200) for dimension in (width, height))
    rate, expected_frames = _frame_rate(ffprobe, source, video)
    output_size = f"{output_width}x{output_height}"
    start = float(Fraction(video.get("start_pts", 0)) * Fraction(video["time_base"]))
    matrix = video.get("color_space")
    scale_matrix = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601",
                    "smpte240m": "smpte240m", "bt2020nc": "bt2020"}.get(matrix)
    output_filters = [f"scale=out_color_matrix={scale_matrix}"] if scale_matrix else []
    if sar not in {"N/A", "0/1", "1/0"}:
        output_filters.append(f"setsar={sar}")
    color_args = []
    for field, option in (("color_space", "-colorspace"), ("color_primaries", "-color_primaries"),
                          ("color_transfer", "-color_trc")):
        if video.get(field) not in {None, "unknown", "reserved"}:
            color_args.extend([option, video[field]])

    common = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
    decode = [*common, "-i", str(source), "-map", "0:v:0", "-fps_mode", "passthrough",
              "-c:v", "rawvideo", "-threads:v", "1", "-pix_fmt", "rgba", "-f", "rawvideo", "pipe:1"]
    encode = [*common, "-y", "-nostats", "-progress", "pipe:1", "-copyts",
              "-itsoffset", str(start), "-f", "rawvideo", "-pixel_format", "rgba",
              "-video_size", output_size, "-framerate", str(rate), "-i", "pipe:0", "-i", str(source),
              "-map", "0:v:0", "-map", "1:a?", "-map_metadata", "1", "-c:a", "copy",
              "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p", *color_args,
              "-fps_mode", "passthrough", "-movflags", "+faststart"]
    if output_filters:
        encode.extend(["-vf", ",".join(output_filters)])

    emit(0, f"正在初始化 NVIDIA DLSS {scale:g}×（{output_size}）")
    with tempfile.TemporaryDirectory(prefix=".dlss-", dir=target.parent) as staging, ExitStack() as stack:
        directory = Path(staging)
        output = directory / "output.mp4"
        logs = [stack.enter_context((directory / f"{stage}.log").open("w+b")) for stage in ("decode", "ngx", "encode")]
        decoder = _spawn(stack, decode, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=logs[0])
        worker_command = [str(worker), str(width), str(height)]
        if percent != 200:
            worker_command.extend([str(output_width), str(output_height)])
        gpu = _spawn(stack, worker_command, stdin=decoder.stdout, stdout=subprocess.PIPE, stderr=logs[1])
        stack.callback(WorkerLifetime(gpu.pid).close)
        decoder.stdout.close()
        encoder = _spawn(stack, [*encode, str(output)], stdin=gpu.stdout, stdout=subprocess.PIPE,
                         stderr=logs[2], text=True, encoding="ascii", errors="replace")
        gpu.stdout.close()
        last_percent = 0
        for line in encoder.stdout:
            if line.startswith("frame="):
                frames = int(line.split("=", 1)[1])
                percent = min(99, frames * 100 // expected_frames)
                if percent > last_percent:
                    emit(percent, f"DLSS 已处理 {frames}/{expected_frames} 帧")
                    last_percent = percent
        codes = [process.wait() for process in (encoder, gpu, decoder)]
        details = []
        for log in logs:
            log.seek(0)
            details.append(log.read().decode("utf-8", errors="replace").strip())
        if any(codes) or not output.is_file() or not output.stat().st_size:
            raise RuntimeError("DLSS 超分失败：" + " | ".join(part[-1000:] for part in details if part))
        rendered = _media_info(ffprobe, output)
        if (rendered["width"], rendered["height"], int(rendered.get("nb_frames", 0))) != (
            output_width, output_height, expected_frames
        ):
            raise RuntimeError("DLSS 输出尺寸或帧数与原片不符")
        output.replace(target)
    emit(100, f"DLSS {scale:g}× 视频已生成")
    return {"engine": "dlss", "device": "nvidia-d3d11", "frames": expected_frames,
            "width": output_width, "height": output_height, "scale": percent / 100, "ngx": details[1]}
