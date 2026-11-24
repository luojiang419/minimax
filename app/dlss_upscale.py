"""使用 Blueforcer 的 D3D12 DLSS 5 神经渲染客户端处理普通视频。"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path

from .clone_depth_runtime import FLAGS
from .dlss5_runtime import check_host, find_media_tools, load_manifest, runtime_directory
from .dlss5_vendor.paths import RuntimeLayout
from .dlss5_vendor.settings import UPSCALING_MODES, DlssOptions, resolve_output_size
from .process_lock import InterProcessLock
from .upscale_settings import DLSS_DEFAULT_SCALE, dlss_scale_percent
from .worker_lifetime import WorkerLifetime

ROOT = Path(__file__).resolve().parents[1]


def _backend(root: Path) -> RuntimeLayout:
    if os.name != "nt":
        raise RuntimeError("DLSS 5 视频超分需要 Windows 和 NVIDIA RTX 30/40/50 系列显卡")
    directory = runtime_directory(root)
    try:
        return RuntimeLayout(directory.resolve()).validate()
    except RuntimeError as error:
        raise RuntimeError(
            f"DLSS 5 本地运行时缺失或不完整（{directory}）"
        ) from error


def inspect_dlss(root: Path) -> dict:
    try:
        gpu = check_host()
        layout = RuntimeLayout(runtime_directory(root))
        from .dlss5_vendor.diagnostics import inspect_bundle
        from .dlss5_vendor.paths import REQUIRED_RUNTIME_FILES

        complete = all((layout.root / name).is_file() for name in REQUIRED_RUNTIME_FILES)
        external = bool(os.environ.get("DLSS5_RUNTIME_DIR"))
        if external and not complete:
            raise RuntimeError(f"DLSS5_RUNTIME_DIR 指定的运行时不完整（{layout.root}）")
        if external and gpu["beta"] and not inspect_bundle(layout)["known_ampere_pair"]:
            raise RuntimeError("RTX 30 系列需要上游验证过的 RenoDX 和 DLSS NR 运行时配对")
        if complete and all(find_media_tools(root)):
            return {"installed": True, "can_prepare": True, "message": f"DLSS 5 运行时已安装 · {gpu['name']}"}
        megabytes = round(load_manifest(root)["archive"]["size"] / 1_000_000)
        return {"installed": False, "can_prepare": True,
                "message": f"首次超分时从魔塔下载并校验 DLSS 5 运行时（约 {megabytes} MB） · {gpu['name']}"}
    except (RuntimeError, ImportError, ValueError, OSError) as error:
        return {"installed": False, "can_prepare": False, "message": str(error)}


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
    if process.stdin:
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass


def _spawn(stack: ExitStack, args: list, **kwargs) -> subprocess.Popen:
    process = subprocess.Popen(args, creationflags=FLAGS, **kwargs)
    stack.callback(_stop, process)
    return process


def _native_options(width: int, height: int, scale: float) -> DlssOptions:
    # 以最接近的上游模式执行神经渲染，再按原有设置导出精确倍率。
    for factor in sorted(UPSCALING_MODES, key=lambda factor: (factor == 1.0, abs(factor - scale))):
        try:
            resolve_output_size(width, height, factor)
        except ValueError:
            continue
        return DlssOptions(upscaling_factor=factor)
    resolve_output_size(width, height, 1.0)  # 报告上游支持的最大尺寸。
    raise AssertionError("未找到可用的 DLSS 5 模式")


def _log_stamp(path: Path) -> tuple[int, int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_ino, stat.st_size


def _stream_frames(decoder, encoder, session, width, height, expected_frames, emit) -> None:
    import cv2
    import numpy as np

    from .dlss5_vendor.motion import TemporalGuide

    render_size = session.render_width, session.render_height
    guide = TemporalGuide(
        *render_size, flow_width=session.options.flow_width,
        scene_change_threshold=session.options.scene_change_threshold,
        enabled=session.options.wants_motion(expected_frames),
    )
    frame_size = width * height * 4
    last_percent = 0
    interpolation = cv2.INTER_AREA if render_size[0] < width else cv2.INTER_LANCZOS4
    for index in range(expected_frames):
        raw = decoder.read(frame_size)
        if len(raw) != frame_size:
            raise RuntimeError(f"DLSS 5 解码仅取得 {index}/{expected_frames} 帧")
        rgba = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 4)
        if render_size != (width, height):
            # 协商尺寸有像素对齐约束，填满画面以保留工作台输出的显示比例。
            rgba = cv2.resize(rgba, render_size, interpolation=interpolation)
        motion = guide.process(rgba)
        enhanced, pts = session.submit(index=index, rgba=rgba, motion=motion.motion, reset=motion.reset, pts=index)
        if pts != index:
            raise RuntimeError(f"DLSS 5 返回的帧顺序异常（第 {index + 1} 帧）")
        encoder.write(memoryview(enhanced).cast("B"))
        percent = min(98, (index + 1) * 100 // expected_frames)
        if percent > last_percent:
            emit(percent, f"DLSS 5 已处理 {index + 1}/{expected_frames} 帧")
            last_percent = percent
    if decoder.read(1):
        raise RuntimeError("DLSS 5 解码帧数超过原片探测结果")


def run_dlss_upscale(source: Path, target: Path, emit=lambda *_: None, *, root: Path = ROOT,
                     scale: float = DLSS_DEFAULT_SCALE) -> dict:
    percent = dlss_scale_percent(scale)
    layout = _backend(root)
    from .dlss5_vendor.session import DlssSession

    ffmpeg, ffprobe = find_media_tools(root)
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
    options = _native_options(width, height, percent / 100)
    render_width, render_height = resolve_output_size(width, height, options.upscaling_factor)
    # H.264 的 yuv420p 输出需要偶数宽高，四舍五入到最近的偶数像素。
    output_width, output_height = (2 * ((dimension * percent + 100) // 200) for dimension in (width, height))
    rate, expected_frames = _frame_rate(ffprobe, source, video)
    output_size = f"{output_width}x{output_height}"
    start = float(Fraction(video.get("start_pts", 0)) * Fraction(video["time_base"]))
    matrix = video.get("color_space")
    scale_matrix = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601",
                    "smpte240m": "smpte240m", "bt2020nc": "bt2020"}.get(matrix)
    resize = (output_width, output_height) != (render_width, render_height)
    scale_options = [f"w={output_width}:h={output_height}:flags=lanczos"] if resize else []
    if scale_matrix:
        scale_options.append(f"out_color_matrix={scale_matrix}")
    output_filters = ["scale=" + ":".join(scale_options)] if scale_options else []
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
    encode = [*common, "-y", "-copyts",
              "-itsoffset", str(start), "-f", "rawvideo", "-pixel_format", "rgba",
              "-video_size", f"{render_width}x{render_height}", "-framerate", str(rate), "-i", "pipe:0", "-i", str(source),
              "-map", "0:v:0", "-map", "1:a?", "-map_metadata", "1", "-c:a", "copy",
              "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p", *color_args,
              "-fps_mode", "passthrough", "-movflags", "+faststart"]
    if output_filters:
        encode.extend(["-vf", ",".join(output_filters)])

    emit(0, f"正在初始化 NVIDIA DLSS 5（{options.mode['name']}，导出 {scale:g}× / {output_size}）")
    with tempfile.TemporaryDirectory(prefix=".dlss-", dir=target.parent) as staging, ExitStack() as stack:
        directory = Path(staging)
        output = directory / "output.mp4"
        logs = [stack.enter_context((directory / f"{stage}.log").open("w+b")) for stage in ("decode", "encode")]
        stack.enter_context(InterProcessLock(layout.root / ".minimax-render.lock", 6 * 3600))
        previous_log = _log_stamp(layout.reshade_log)
        session = DlssSession(layout, options, input_width=width, input_height=height, frame_count=expected_frames)
        stack.callback(session.abort)
        stack.callback(WorkerLifetime(session.pid).close)
        decoder = _spawn(stack, decode, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=logs[0])
        encoder = _spawn(stack, [*encode, str(output)], stdin=subprocess.PIPE, stderr=logs[1])
        try:
            _stream_frames(decoder.stdout, encoder.stdin, session, width, height, expected_frames, emit)
            encoder.stdin.close()
        except BrokenPipeError as error:
            encoder.wait()
            logs[1].seek(0)
            raise RuntimeError(f"DLSS 5 编码失败：{logs[1].read().decode(errors='replace')[-1000:]}") from error
        session.close()
        codes = [decoder.wait(), encoder.wait()]
        if any(codes) or not output.is_file() or not output.stat().st_size:
            for log in logs:
                log.seek(0)
            details = " | ".join(log.read().decode(errors="replace")[-1000:].strip() for log in logs)
            raise RuntimeError(f"DLSS 5 视频处理失败（解码/编码退出码 {codes}）：{details}")
        if _log_stamp(layout.reshade_log) == previous_log:
            raise RuntimeError("DLSS 5 本次运行没有写入 ReShade 日志，无法验证 NGX Feature 18")
        feature = session.feature_report()
        emit(99, "已验证 DLSS 5 NGX Feature 18 神经渲染，正在检查成片")
        rendered = _media_info(ffprobe, output)
        if (rendered["width"], rendered["height"], int(rendered.get("nb_frames", 0))) != (
            output_width, output_height, expected_frames
        ):
            raise RuntimeError("DLSS 输出尺寸或帧数与原片不符")
        output.replace(target)
    emit(100, f"DLSS 5 {scale:g}× 视频已生成")
    return {"engine": "dlss", "device": "nvidia-d3d12", "frames": expected_frames,
            "width": output_width, "height": output_height, "scale": percent / 100,
            "native_scale": options.upscaling_factor, "ngx": "\n".join(feature["evidence"]), "feature_18": feature}
