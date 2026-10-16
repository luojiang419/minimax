"""原片区域保留隔离进程；通用对象跟踪，不套用人物分割。"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np

from app.clone_depth_runtime import find_tool
from app.clone_preservation import (
    composite_subject_frame,
    protection_mask,
    validate_preservation,
)
from app.clone_region_worker import extract_tracking_masks

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def probe(path):
    value = subprocess.check_output([find_tool(ROOT, "ffprobe") or "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)], creationflags=FLAGS)
    video = next(item for item in json.loads(value)["streams"] if item["codec_type"] == "video")
    numerator, denominator = map(int, video["avg_frame_rate"].split("/"))
    return video["width"], video["height"], numerator / denominator


def decode(path, start, duration, size, fps):
    count = round(duration * fps)
    data = subprocess.check_output([find_tool(ROOT, "ffmpeg") or "ffmpeg", "-v", "error", "-ss", str(start), "-i", str(path),
        "-t", str(duration), "-vf", f"scale={size[0]}:{size[1]},fps={fps}", "-frames:v", str(count),
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"], creationflags=FLAGS)
    frames = np.frombuffer(data, np.uint8).reshape(-1, size[1], size[0], 3)
    if len(frames) != count:
        raise ValueError("视频长度不足以覆盖原片区间，不能静默拉伸或补帧")
    return frames


def emit(percent, message):
    print(json.dumps({"type": "progress", "percent": percent, "message": message}, ensure_ascii=False), flush=True)


def main():
    task = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    directory = Path(task["directory"])
    directory.mkdir(parents=True, exist_ok=True)
    duration = task["end"] - task["start"]
    settings = validate_preservation(task["settings"], duration)
    width, height, fps = probe(task["source"])
    _, _, generated_fps = probe(task["generated"])
    for target in settings["targets"]:
        if any(round(target["end"] * rate) <= round(target["start"] * rate) for rate in (fps, generated_fps)):
            raise ValueError("替换对象区间不足一帧，请扩大时间范围")
    source = decode(task["source"], task["start"], duration, (width, height), fps)
    generated = decode(task["generated"], 0, duration, (width, height), generated_fps)
    masks = []
    for label, frames, rate in (("source", source, fps), ("generated", generated, generated_fps)):
        union = np.zeros(frames.shape[:3], np.uint8)
        for index, target in enumerate(settings["targets"]):
            region = {**target, "fill": "track"}
            current_phase = len(masks)
            def report(percent, message, slot=index, side=label, phase=current_phase):
                emit(round((phase + slot / len(settings["targets"]) + percent / 100 / len(settings["targets"])) * 35),
                     f"跟踪{'原片' if side == 'source' else '替换片'}对象 {slot + 1} · {message}")
            current = extract_tracking_masks(frames, [region], directory, task["tracking_model"],
                report,
                fps=rate, refine_people=False)
            union = np.maximum(union, current)
        masks.append(union)
    source_masks, generated_masks = masks
    output = np.empty_like(source)
    effective = np.zeros(source.shape[:3], bool)
    protected_all = np.zeros(source.shape[:3], bool)
    appearance_state = {}
    for index, frame in enumerate(source):
        seconds = index / fps
        other = min(round(seconds * generated_fps), len(generated) - 1)
        protected = protection_mask((height, width), settings["protected"], seconds)
        output[index], effective[index] = composite_subject_frame(frame, generated[other], source_masks[index], generated_masks[other], protected, appearance_state)
        protected_all[index] = protected
    master = Path(task["output"]).with_suffix(".mkv")
    subprocess.run([find_tool(ROOT, "ffmpeg") or "ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0", "-an", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgr0", str(master)],
        input=output.tobytes(), capture_output=True, check=True, creationflags=FLAGS)
    decoded = decode(master, 0, duration, (width, height), fps)
    differences = np.abs(decoded.astype(np.int16) - source.astype(np.int16))
    outside_error = int(differences[~effective].max()) if np.any(~effective) else 0
    protected_error = int(differences[protected_all].max()) if np.any(protected_all) else 0
    if outside_error or protected_error:
        raise RuntimeError("无损母版未通过原片区域保留校验")
    emit(90, "未编辑区域与保护区校验通过，正在保留原片音轨")
    subprocess.run([find_tool(ROOT, "ffmpeg") or "ffmpeg", "-v", "error", "-y", "-i", str(master), "-ss", str(task["start"]), "-i", task["source"],
        "-map", "0:v:0", "-map", "1:a:0?", "-t", str(duration), "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-movflags", "+faststart", task["output"]], capture_output=True, check=True, creationflags=FLAGS)
    np.savez_compressed(directory / "preservation-masks.npz", source=source_masks, generated=generated_masks, effective=effective, protected=protected_all)
    metrics = {"schema": "clone.subject-preservation/v1", "source_width": width, "source_height": height,
        "fps": fps, "frames": len(source), "duration": duration, "outside_edit_max_error": outside_error,
        "protected_max_error": protected_error, "verified_master": str(master), "source_audio_policy": "copy_if_present",
        "changed_fraction": float(effective.mean()), "note": "零差异基于重新解码的无损母版；MP4 允许编码差异，不证明对象身份或动作逐帧一致。"}
    (directory / "preservation.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"type": "result", "result": metrics}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
