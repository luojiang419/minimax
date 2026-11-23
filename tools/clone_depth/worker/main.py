from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from worker.depth_controls import DepthControls, apply_depth_controls, normalize_relative_depth
    from worker.models import MODEL_PROFILES, get_profile, infer_depths, model_status, unload_cached_models
else:
    from .depth_controls import DepthControls, apply_depth_controls, normalize_relative_depth
    from .models import MODEL_PROFILES, get_profile, infer_depths, model_status, unload_cached_models


LAB_ROOT = Path(__file__).resolve().parents[1]
ACTIVE_REQUEST_ID = ""
PERSON_MASK_NAME = "human_segmentation_pphumanseg_2023mar.onnx"


def emit(event_type: str, **payload: Any) -> None:
    request = {"requestId": ACTIVE_REQUEST_ID} if ACTIVE_REQUEST_ID else {}
    print(json.dumps({"type": event_type, **request, **payload}, ensure_ascii=False), flush=True)


def progress(percent: int, message: str) -> None:
    emit("progress", percent=max(0, min(100, int(percent))), message=message)


def find_binary(name: str) -> str:
    value = shutil.which(name)
    if not value:
        raise FileNotFoundError(f"未找到 {name}，请先安装 FFmpeg 并加入 PATH")
    return value


def _hidden_process_kwargs() -> dict[str, Any]:
    if os.name != "nt":
        return {}
    return {"creationflags": 0x08000000}


def probe_video(path: Path) -> dict[str, Any]:
    command = [
        find_binary("ffprobe"),
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,duration:format=duration",
        "-of",
        "json",
        str(path),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", **_hidden_process_kwargs())
    if completed.returncode != 0:
        raise RuntimeError(f"FFprobe 无法读取视频：{completed.stderr.strip()}")
    data = json.loads(completed.stdout)
    streams = data.get("streams") or []
    if not streams:
        raise ValueError("输入文件没有视频轨道")
    stream = streams[0]

    def fraction(value: str | None) -> float:
        if not value or value in {"0/0", "N/A"}:
            return 0.0
        numerator, _, denominator = value.partition("/")
        return float(numerator) / max(float(denominator or 1), 1e-9)

    fps = fraction(stream.get("avg_frame_rate")) or fraction(stream.get("r_frame_rate"))
    duration = float(stream.get("duration") or data.get("format", {}).get("duration") or 0)
    return {
        "width": int(stream["width"]),
        "height": int(stream["height"]),
        "fps": fps,
        "duration": duration,
        "frameCount": int(stream.get("nb_frames") or round(duration * fps) or 0),
    }


def _scaled_size(width: int, height: int, max_resolution: int) -> tuple[int, int]:
    scale = 1.0 if max_resolution <= 0 else min(1.0, max_resolution / max(width, height))
    output_width = max(2, int(round(width * scale / 2.0)) * 2)
    output_height = max(2, int(round(height * scale / 2.0)) * 2)
    return output_width, output_height


def read_video_frames(
    path: Path,
    target_fps: float,
    max_frames: int,
    max_resolution: int,
) -> tuple[np.ndarray, float, dict[str, Any]]:
    info = probe_video(path)
    fps = float(target_fps if target_fps > 0 else info["fps"])
    if info["fps"] > 0:
        fps = min(fps, float(info["fps"]))
    fps = max(fps, 1.0)
    width, height = _scaled_size(info["width"], info["height"], max_resolution)
    filters = []
    if target_fps > 0:
        filters.append(f"fps={fps:.8f}")
    if (width, height) != (info["width"], info["height"]):
        filters.append(f"scale={width}:{height}:flags=lanczos")
    command = [
        find_binary("ffmpeg"),
        "-v",
        "error",
        "-i",
        str(path),
        "-an",
        "-sn",
    ]
    if filters:
        command.extend(["-vf", ",".join(filters)])
    command.extend([
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
    ])
    if max_frames > 0:
        command.extend(["-frames:v", str(max_frames)])
    command.append("pipe:1")
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_hidden_process_kwargs())
    frame_bytes = width * height * 3
    frames: list[np.ndarray] = []
    assert process.stdout is not None
    while True:
        raw = process.stdout.read(frame_bytes)
        if not raw:
            break
        if len(raw) != frame_bytes:
            process.kill()
            raise RuntimeError("视频解码得到不完整帧")
        frames.append(np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3).copy())
    stderr = process.stderr.read().decode("utf-8", errors="replace") if process.stderr else ""
    return_code = process.wait()
    if return_code != 0:
        raise RuntimeError(f"FFmpeg 视频解码失败：{stderr.strip()}")
    if not frames:
        raise ValueError("输入视频没有可解码帧")
    info.update(
        {
            "processedWidth": width,
            "processedHeight": height,
            "processedFps": fps,
            "processedFrames": len(frames),
            "completeExtraction": target_fps <= 0 and max_frames <= 0,
            "sourceFpsPreserved": target_fps <= 0,
            "sourceResolutionPreserved": max_resolution <= 0,
        }
    )
    return np.stack(frames, axis=0), fps, info


def encode_gray_video(frames: np.ndarray, fps: float, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    height, width = frames.shape[1:3]
    command = [
        find_binary("ffmpeg"),
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-s:v",
        f"{width}x{height}",
        "-r",
        f"{fps:.8f}",
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "15",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_hidden_process_kwargs())
    assert process.stdin is not None
    try:
        for frame in np.asarray(frames, dtype=np.uint8):
            process.stdin.write(np.ascontiguousarray(frame).tobytes())
        process.stdin.close()
        stderr = process.stderr.read().decode("utf-8", errors="replace") if process.stderr else ""
        return_code = process.wait()
    except BaseException:
        process.kill()
        process.wait()
        raise
    if return_code != 0:
        raise RuntimeError(f"FFmpeg 深度视频编码失败：{stderr.strip()}")


def extract_person_masks(frames: np.ndarray) -> np.ndarray:
    import cv2

    model_root = Path(os.getenv("SHIYIN_VIDEO_DEPTH_MODEL_ROOT") or LAB_ROOT / "runtime" / "models")
    model_path = model_root / "person-mask" / PERSON_MASK_NAME
    if not model_path.is_file():
        raise FileNotFoundError("人物分割模型尚未安装，请重新开始任务以完成组件准备")
    try:
        net = cv2.dnn.readNet(str(model_path))
        net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
    except cv2.error as error:
        raise RuntimeError("人物分割模型加载失败") from error
    masks: list[np.ndarray] = []
    detected_frames = 0
    total = max(len(frames), 1)
    for index, frame in enumerate(frames):
        rgb = cv2.resize(frame, (192, 192), interpolation=cv2.INTER_AREA).astype(np.float32) / 127.5 - 1.0
        net.setInput(cv2.dnn.blobFromImage(rgb))
        try:
            prediction = net.forward()
        except cv2.error as error:
            raise RuntimeError(f"第 {index + 1} 帧人物分割失败") from error
        if prediction.shape != (1, 2, 192, 192) or not np.isfinite(prediction).all():
            raise RuntimeError(f"第 {index + 1} 帧人物分割输出无效")
        probability = cv2.resize(
            prediction[0, 1],
            (frame.shape[1], frame.shape[0]),
            interpolation=cv2.INTER_LINEAR,
        )
        matte = np.clip((probability - 0.42) / 0.4, 0.0, 1.0)
        if np.count_nonzero(probability > 0.5) >= 16:
            detected_frames += 1
        else:
            matte.fill(0.0)
        masks.append(np.rint(matte * 255.0).astype(np.uint8))
        if index == 0 or (index + 1) % max(1, total // 20) == 0 or index + 1 == total:
            progress(82 + round((index + 1) / total * 6), f"人物分割 {index + 1}/{total} 帧")
    if detected_frames == 0:
        raise ValueError("没有识别到人物，请使用人物清晰的视频或切换专业模式")
    return np.stack(masks, axis=0)


def apply_person_masks(frames: np.ndarray, masks: np.ndarray | None) -> np.ndarray:
    output = np.asarray(frames, dtype=np.uint8)
    if masks is None:
        return output
    mask_values = np.asarray(masks, dtype=np.float32)
    if output.shape != mask_values.shape:
        raise ValueError("深度视频与人物掩码尺寸不一致")
    return np.rint(output.astype(np.float32) * (mask_values / 255.0)).astype(np.uint8)


def run_infer(args: argparse.Namespace) -> dict[str, Any]:
    started = time.perf_counter()
    input_path = Path(args.input).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"输入视频不存在：{input_path}")
    profile = get_profile(args.model)
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    progress(5, "正在读取视频信息")
    frames, fps, video_info = read_video_frames(input_path, args.target_fps, args.max_frames, args.max_resolution)
    progress(20, f"已解码 {len(frames)} 帧，准备加载模型")
    depths, gpu_memory = infer_depths(LAB_ROOT, profile.key, frames, fps, args.input_size, progress)
    if depths.shape[0] != frames.shape[0]:
        raise RuntimeError(f"模型输出帧数 {depths.shape[0]} 与输入帧数 {frames.shape[0]} 不一致")
    extraction_mode = str(getattr(args, "extraction_mode", "professional"))
    if extraction_mode not in {"person", "professional"}:
        raise ValueError("提取模式必须是 person 或 professional")
    person_mask_model = str(getattr(args, "person_mask_model", "lite"))
    if person_mask_model not in {"lite", "quality"}:
        raise ValueError("人物分割档位必须是 lite 或 quality")
    masks = None
    if extraction_mode == "person":
        progress(82, f"正在使用 {person_mask_model} 档分割人物")
        if person_mask_model == "quality":
            if __package__ in (None, ""):
                from worker.quality_person_mask import extract_quality_masks
            else:
                from .quality_person_mask import extract_quality_masks
            masks = extract_quality_masks(frames, progress)
        else:
            masks = extract_person_masks(frames)
    progress(88 if masks is not None else 82, "正在归一化 Relative Depth")
    normalized, normalization = normalize_relative_depth(depths, masks > 127 if masks is not None else None)
    raw_path = output_dir / "depth-relative-normalized.npz"
    raw_payload = {"depths": normalized.astype(np.float16), "fps": np.float32(fps)}
    if masks is not None:
        raw_payload["masks"] = masks
    np.savez_compressed(raw_path, **raw_payload)
    controls = DepthControls.from_mapping(json.loads(args.params_json))
    video_path = output_dir / "depth-preview.mp4"
    progress(90, "正在应用深度参数并编码 H.264")
    encoded_frames = apply_person_masks(apply_depth_controls(normalized, controls), masks)
    encode_gray_video(encoded_frames, fps, video_path)
    elapsed = time.perf_counter() - started
    metadata = {
        "schema": "shiyin.video-depth-lab/v1",
        "createdAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "input": {"path": str(input_path), "name": input_path.name, **video_info},
        "model": {
            "key": profile.key,
            "label": profile.label,
            "encoder": profile.encoder,
            "precision": profile.precision,
            "depthType": profile.depth_type,
            "inputSize": args.input_size,
            "inferLen": profile.infer_len,
            "overlap": profile.overlap,
            "keyframes": list(profile.keyframes),
            "interpLen": profile.interp_len,
            "licenseNotice": profile.license_notice,
            "sourceRevision": profile.source_revision,
            "checkpointSha256": profile.checkpoint_sha256,
            "inferenceSeed": 0,
        },
        "parameters": controls.as_camel_dict(),
        "extractionMode": extraction_mode,
        "personSegmentation": {
            "enabled": masks is not None,
            "tier": person_mask_model if masks is not None else None,
            "model": ("BiRefNet" if person_mask_model == "quality" else PERSON_MASK_NAME) if masks is not None else None,
            "detectedFrames": int(np.count_nonzero(np.any(masks > 127, axis=(1, 2)))) if masks is not None else None,
        },
        "normalization": normalization,
        "gpuMemory": gpu_memory,
        "elapsedSeconds": round(elapsed, 3),
        "rawDepthPath": str(raw_path),
        "outputVideoPath": str(video_path),
    }
    metadata_path = output_dir / "run-metadata.json"
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    progress(100, "深度视频已生成")
    return {**metadata, "metadataPath": str(metadata_path), "outputDirectory": str(output_dir)}


def run_postprocess(args: argparse.Namespace) -> dict[str, Any]:
    raw_path = Path(args.raw).resolve()
    if not raw_path.is_file():
        raise FileNotFoundError(f"原始深度数据不存在：{raw_path}")
    payload = np.load(raw_path)
    depths = np.asarray(payload["depths"], dtype=np.float32)
    fps = float(payload["fps"])
    controls = DepthControls.from_mapping(json.loads(args.params_json))
    masks = np.asarray(payload["masks"], dtype=np.uint8) if "masks" in payload.files else None
    output = Path(args.output).resolve()
    progress(20, "正在应用深度参数")
    encoded_frames = apply_person_masks(apply_depth_controls(depths, controls), masks)
    encode_gray_video(encoded_frames, fps, output)
    progress(100, "参数预览视频已更新")
    return {"outputVideoPath": str(output), "parameters": controls.as_camel_dict(), "fps": fps}


def run_batch(args: argparse.Namespace) -> dict[str, Any]:
    """Run manifest entries serially so CUDA memory is never shared by jobs."""
    manifest_path = Path(args.manifest).resolve()
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError("批处理清单必须包含至少一个 items 项")
    if len(items) > 500:
        raise ValueError("一次批处理最多支持 500 个视频")
    root = Path(args.output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index} 个批处理项必须是对象")
        input_path = Path(str(item.get("input") or "")).resolve()
        if not input_path.is_file():
            raise FileNotFoundError(f"第 {index} 个输入视频不存在：{input_path}")
        model = str(item.get("model") or args.model)
        profile = get_profile(model)
        output_dir = root / f"{index:03d}-{input_path.stem}-{model.replace('_', '-')}"
        progress(round((index - 1) / len(items) * 100), f"批处理 {index}/{len(items)}：{input_path.name}")
        request = argparse.Namespace(
            input=str(input_path), output_dir=str(output_dir), model=model,
            input_size=int(item.get("inputSize") or profile.default_input_size),
            target_fps=float(item.get("targetFps", -1)), max_frames=int(item.get("maxFrames", -1)),
            max_resolution=int(item.get("maxResolution", -1)),
            extraction_mode=str(item.get("extractionMode") or getattr(args, "extraction_mode", "professional")),
            person_mask_model=str(item.get("personMaskModel") or getattr(args, "person_mask_model", "lite")),
            params_json=json.dumps(item.get("parameters") or {}, ensure_ascii=False),
        )
        try:
            results.append({"status": "done", "result": run_infer(request)})
        except BaseException as error:
            results.append({"status": "failed", "input": str(input_path), "error": str(error)})
        finally:
            unload_cached_models()
    summary = {"schema": "shiyin.video-depth-lab.batch/v1", "manifest": str(manifest_path), "outputRoot": str(root), "items": results}
    (root / "batch-metadata.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    progress(100, "批处理已完成")
    return summary


def run_status() -> dict[str, Any]:
    import torch

    ffmpeg = shutil.which("ffmpeg")
    models = model_status(LAB_ROOT)
    return {
        "ready": bool(ffmpeg and all(row["ready"] for row in models)),
        "runtimeReady": bool(ffmpeg),
        "device": "cuda" if torch.cuda.is_available() else "cpu",
        "python": sys.executable,
        "pythonVersion": sys.version.split()[0],
        "torchVersion": torch.__version__,
        "cudaAvailable": torch.cuda.is_available(),
        "cudaVersion": torch.version.cuda,
        "cudaArchitectures": torch.cuda.get_arch_list(),
        "gpuComputeCapability": list(torch.cuda.get_device_capability(0)) if torch.cuda.is_available() else [],
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "",
        "gpuMemoryBytes": torch.cuda.get_device_properties(0).total_memory if torch.cuda.is_available() else 0,
        "ffmpeg": ffmpeg or "",
        "models": models,
    }


def run_stdio() -> int:
    global ACTIVE_REQUEST_ID
    for line in sys.stdin:
        try:
            request = json.loads(line)
            ACTIVE_REQUEST_ID = str(request.get("id") or "")
            operation = str(request.get("op") or "")
            if operation == "shutdown":
                return 0
            if operation != "infer":
                raise ValueError("不支持的 worker 操作")
            args = argparse.Namespace(
                model=str(request.get("model") or "vda_small_fp16_relative"),
                input=str(request.get("input") or ""),
                output_dir=str(request.get("output_dir") or ""),
                input_size=int(request.get("input_size") or 322),
                target_fps=float(request.get("target_fps", -1)),
                max_frames=int(request.get("max_frames", -1)),
                max_resolution=int(request.get("max_resolution", -1)),
                extraction_mode=str(request.get("extraction_mode") or "professional"),
                person_mask_model=str(request.get("person_mask_model") or "lite"),
                params_json=json.dumps(request.get("params") or {}, ensure_ascii=False),
            )
            emit("result", result=run_infer(args))
        except BaseException as error:
            emit("error", error=str(error), errorType=type(error).__name__)
            traceback.print_exc(file=sys.stderr)
        finally:
            ACTIVE_REQUEST_ID = ""
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SHIYIN 视频深度统一推理 worker")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("status")
    probe = subparsers.add_parser("probe")
    probe.add_argument("--input", required=True)

    infer = subparsers.add_parser("infer")
    infer.add_argument("--model", choices=sorted(MODEL_PROFILES), required=True)
    infer.add_argument("--input", required=True)
    infer.add_argument("--output-dir", required=True)
    infer.add_argument("--input-size", type=int, required=True)
    infer.add_argument("--target-fps", type=float, default=-1.0)
    infer.add_argument("--max-frames", type=int, default=-1)
    infer.add_argument("--max-resolution", type=int, default=-1)
    infer.add_argument("--extraction-mode", choices=["person", "professional"], default="professional")
    infer.add_argument("--person-mask-model", choices=["lite", "quality"], default="lite")
    infer.add_argument("--params-json", default="{}")

    post = subparsers.add_parser("postprocess")
    post.add_argument("--raw", required=True)
    post.add_argument("--output", required=True)
    post.add_argument("--params-json", default="{}")
    batch = subparsers.add_parser("batch")
    batch.add_argument("--manifest", required=True)
    batch.add_argument("--output-root", required=True)
    batch.add_argument("--model", choices=sorted(MODEL_PROFILES), default="vda_small_fp16_relative")
    batch.add_argument("--extraction-mode", choices=["person", "professional"], default="professional")
    batch.add_argument("--person-mask-model", choices=["lite", "quality"], default="lite")
    serve = subparsers.add_parser("serve")
    # Keep infer-shaped arguments for older launch wrappers that inspect the command.
    serve.add_argument("--model")
    serve.add_argument("--input")
    serve.add_argument("--output-dir")
    serve.add_argument("--input-size")
    serve.add_argument("--target-fps")
    serve.add_argument("--max-frames")
    serve.add_argument("--max-resolution")
    serve.add_argument("--params-json")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "serve":
            return run_stdio()
        if args.command == "status":
            result = run_status()
        elif args.command == "probe":
            input_path = Path(args.input).resolve()
            result = {"path": str(input_path), "name": input_path.name, **probe_video(input_path)}
        elif args.command == "infer":
            result = run_infer(args)
        elif args.command == "postprocess":
            result = run_postprocess(args)
        else:
            result = run_batch(args)
        emit("result", result=result)
        return 0
    except BaseException as error:
        emit("error", error=str(error), errorType=type(error).__name__)
        traceback.print_exc(file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
