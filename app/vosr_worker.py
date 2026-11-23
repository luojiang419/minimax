"""隔离进程执行 VOSR2，退出后释放模型；视频只流式保留当前帧。"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def select_runtime_profile(total_bytes: int, free_bytes: int, mode: str = "auto") -> dict:
    """按实际空闲显存决定驻留及批量；分块尺寸和计算精度不随之改变。"""
    if mode not in {"auto", "low_memory", "resident"}:
        raise ValueError("VOSR显存模式无效")
    gib = 1024**3
    resident = total_bytes >= 24 * gib and free_bytes >= 12 * gib and mode != "low_memory"
    if mode == "resident" and not resident:
        raise RuntimeError("VOSR GPU常驻模式至少需要24GB显卡和12GB空闲显存")
    # 实机同片对照中，大批量未改善稳态速度，且放大了局部像素差异。
    # 自动模式保留原单块计算顺序，只启用模型常驻和 GPU 颜色/量化管线。
    return {"mode": "resident" if resident else "low_memory",
            "keep_models_loaded": resident, "tile_batch_size": 1,
            "vae_tile_batch_size": 1,
            "gpu_pipeline": resident, "total_vram_bytes": total_bytes, "free_vram_bytes": free_bytes}


def probe_video(ffprobe, source):
    result = subprocess.run(
        [
            str(ffprobe),
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(source),
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        creationflags=FLAGS,
    )
    data = json.loads(result.stdout)
    stream = next(
        (item for item in data["streams"] if item["codec_type"] == "video"), None
    )
    if stream is None:
        raise ValueError("VOSR 2.0 输入没有视频流")
    fps = Fraction(stream.get("avg_frame_rate", "0/1"))
    if fps <= 0:
        raise ValueError("VOSR 2.0 无法读取原片帧率")
    return {
        "width": int(stream["width"]),
        "height": int(stream["height"]),
        "fps": str(fps),
        "frames": int(stream.get("nb_frames", 0)),
        "duration": float(
            stream.get("duration") or data.get("format", {}).get("duration", 0)
        ),
        "audio": any(item["codec_type"] == "audio" for item in data["streams"]),
    }


def _read_frame(stream, size):
    data = bytearray()
    while len(data) < size:
        block = stream.read(size - len(data))
        if not block:
            if data:
                raise RuntimeError("VOSR 2.0 解码得到不完整视频帧")
            return None
        data.extend(block)
    return data


def run(task, emit):
    import numpy as np
    import torch

    from third_party.vosr2.inference import run_vosr2
    from third_party.vosr2.loader import load_vosr2

    source, target = Path(task["source"]), Path(task["output"])
    info = probe_video(task["ffprobe"], source)
    w, h, fps = info["width"], info["height"], info["fps"]
    if min(w, h) < 16:
        raise ValueError("VOSR 2.0 视频宽高至少为 16 像素")
    dtype = "bf16" if torch.cuda.is_bf16_supported() else "fp16"
    free, total = torch.cuda.mem_get_info() if torch.cuda.is_available() else (0, 0)
    profile = select_runtime_profile(total, free, os.environ.get("MINIMAX_VOSR_MEMORY_MODE", "auto"))
    emit(0, f"VOSR 2.0 · {profile['mode']} · 分块批量{profile['tile_batch_size']} · VAE批量{profile['vae_tile_batch_size']}")
    emit(0, "VOSR 2.0 · 正在加载 DiT、VAE 与视觉编码器")
    torch.cuda.reset_peak_memory_stats()
    model = load_vosr2(Path(task["bundle"]), dtype,
                       keep_models_loaded=profile["keep_models_loaded"],
                       vae_tile_batch_size=profile["vae_tile_batch_size"])
    memory_fallbacks = []
    target.parent.mkdir(parents=True, exist_ok=True)
    decoder = encoder = None
    from app.worker_lifetime import WorkerLifetime

    lifetimes = []
    with tempfile.TemporaryFile() as decode_log, tempfile.TemporaryFile() as encode_log:
        try:
            decoder = subprocess.Popen(
                [
                    task["ffmpeg"],
                    "-v",
                    "error",
                    "-noautorotate",
                    "-i",
                    str(source),
                    "-map",
                    "0:v:0",
                    "-vsync",
                    "0",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "pipe:1",
                ],
                stdout=subprocess.PIPE,
                stderr=decode_log,
                creationflags=FLAGS,
            )
            lifetimes.append(WorkerLifetime(decoder.pid))
            encoder = subprocess.Popen(
                [
                    task["ffmpeg"],
                    "-v",
                    "error",
                    "-y",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-s",
                    f"{w * 2}x{h * 2}",
                    "-framerate",
                    fps,
                    "-i",
                    "pipe:0",
                    "-i",
                    str(source),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a?",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(target),
                ],
                stdin=subprocess.PIPE,
                stderr=encode_log,
                creationflags=FLAGS,
            )
            lifetimes.append(WorkerLifetime(encoder.pid))
            count = 0
            with torch.inference_mode():
                while (frame := _read_frame(decoder.stdout, w * h * 3)) is not None:
                    image = (
                        torch.from_numpy(
                            np.frombuffer(frame, dtype=np.uint8).reshape(h, w, 3).copy()
                        )
                        .unsqueeze(0)
                        .float()
                        / 255
                    )
                    # 每帧使用相同 seed，避免人为引入逐帧随机噪声变化；这不等价于时序建模。
                    while True:
                        try:
                            result = run_vosr2(
                                model, image, upscale=2, seed=42,
                                color_alignment="wavelet", tile_size=512, tile_overlap=64,
                                vae_tile_size=512, vae_tile_overlap=64,
                                tile_batch_size=profile["tile_batch_size"],
                                gpu_pipeline=profile["gpu_pipeline"],
                            )
                            break
                        except torch.cuda.OutOfMemoryError:
                            if max(profile["tile_batch_size"], profile["vae_tile_batch_size"]) > 1:
                                profile["tile_batch_size"] = max(1, profile["tile_batch_size"] // 2)
                                profile["vae_tile_batch_size"] = max(1, profile["vae_tile_batch_size"] // 2)
                                model.vae_tile_batch_size = profile["vae_tile_batch_size"]
                            elif profile["keep_models_loaded"]:
                                model.use_low_memory()
                                profile.update(mode="low_memory_fallback", keep_models_loaded=False, gpu_pipeline=False)
                            else:
                                raise
                            memory_fallbacks.append({"frame": count + 1, **profile})
                            torch.cuda.empty_cache()
                            emit(round(count * 98 / max(1, info["frames"])),
                                 f"显存不足，缩小推理批量至{profile['tile_batch_size']}，保留原尺寸和全部帧")
                    pixels = (
                        result[0]
                        .float()
                        .clamp(0, 1)
                        .mul(255)
                        .round()
                        .to(torch.uint8)
                        .cpu()
                        .numpy()
                    )
                    if (
                        pixels.shape != (h * 2, w * 2, 3)
                        or not torch.isfinite(result).all().item()
                    ):
                        raise RuntimeError("VOSR 2.0 推理尺寸或像素无效")
                    encoder.stdin.write(pixels.tobytes())
                    count += 1
                    emit(
                        min(98, round(count * 98 / max(1, info["frames"]))),
                        f"VOSR 2.0 · 2× · {count}/{info['frames'] or '?'} 帧 · 512px 分块",
                    )
            decoder.stdout.close()
            encoder.stdin.close()
            if decoder.wait(timeout=120) or encoder.wait(timeout=120) or not count:
                decode_log.seek(0)
                encode_log.seek(0)
                raise RuntimeError(
                    "VOSR 2.0 编解码失败："
                    + (decode_log.read() + encode_log.read()).decode(
                        "utf-8", "replace"
                    )[-1500:]
                )
            output = probe_video(task["ffprobe"], target)
            if (output["width"], output["height"]) != (w * 2, h * 2) or output[
                "frames"
            ] != count:
                raise RuntimeError("VOSR 2.0 输出尺寸或帧数不完整")
            if info["frames"] and count != info["frames"]:
                raise RuntimeError("VOSR 2.0 解码帧数与原片不符")
            if output["audio"] != info["audio"] or abs(
                output["duration"] - info["duration"]
            ) > max(0.1, 1 / float(Fraction(fps))):
                raise RuntimeError("VOSR 2.0 输出时长或音频与原片不符")
            emit(100, "VOSR 2.0 · 2× 超分完成")
            return {
                "engine": "vosr2",
                "model": "VOSR2-1.4B-onestep",
                "frames": count,
                "width": w * 2,
                "height": h * 2,
                "device": "cuda",
                "runtime_profile": profile,
                "memory_fallbacks": memory_fallbacks,
                "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
                "peak_reserved_bytes": torch.cuda.max_memory_reserved(),
            }
        finally:
            for process in (decoder, encoder):
                if process is not None:
                    if process.poll() is None:
                        process.kill()
                    process.wait()
                    if process.stdout:
                        process.stdout.close()
                    if process.stdin:
                        process.stdin.close()
            for lifetime in lifetimes:
                lifetime.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dependency-path", action="append", default=[])
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("task", nargs="?")
    args = parser.parse_args()
    args.dependency_path = [str(Path(name).resolve()) for name in args.dependency_path]
    sys.path[:0] = [str(ROOT), *args.dependency_path]
    dll_handles = []
    for name in args.dependency_path:
        path = Path(name)
        for directory in (path, path / "torch/lib", path / "numpy.libs"):
            if directory.is_dir() and hasattr(os, "add_dll_directory"):
                dll_handles.append(os.add_dll_directory(str(directory)))
    if args.probe:
        for name in ("cv2", "einops", "numpy", "safetensors"):
            importlib.import_module(name)
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError("VOSR 2.0 需要 NVIDIA CUDA，不自动回退 CPU")
        torch.ones(1, device="cuda").sum().item()
        print(json.dumps({"cuda": torch.version.cuda, "torch": torch.__version__}))
        return
    if not args.task:
        parser.error("需要任务文件或 --probe")
    def emit(percent, message):
        print(json.dumps({"percent": percent, "message": message}, ensure_ascii=False), flush=True)
    result = run(json.loads(Path(args.task).read_text(encoding="utf-8")), emit)
    print(json.dumps({"result": result}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
