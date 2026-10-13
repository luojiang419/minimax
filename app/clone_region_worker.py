"""演员区域预处理隔离进程；按用户范围生成去外观视频和可检查遮罩。"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.clone_depth_runtime import find_tool
from app.clone_region import (
    align_region_result,
    encode_video,
    neutralize,
    read_video,
    validate_regions,
)


def main():
    import numpy as np

    from tools.clone_depth.worker.quality_person_mask import extract_quality_masks

    task = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    directory = Path(task["directory"])
    frames = read_video(task["source"], tuple(task["size"]))
    regions = validate_regions(task["regions"], len(frames) / 24)
    if task.get("operation") == "align":
        generated = read_video(task["generated"], tuple(task["size"]))
        aligned, plan = align_region_result(frames, generated, regions)
        (directory / "alignment.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
        encode_video(aligned, task["output"], find_tool(ROOT, "ffmpeg"))
        if task.get("source_audio"):
            import subprocess

            output = Path(task["output"])
            muxed = output.with_suffix(".audio.partial.mp4")
            subprocess.run([find_tool(ROOT, "ffmpeg"), "-v", "error", "-y", "-i", str(output),
                            "-ss", str(task.get("audio_start", 0)), "-i", task["source_audio"],
                            "-map", "0:v:0", "-map", "1:a:0?", "-t", str(len(frames) / 24),
                            "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", str(muxed)],
                           capture_output=True, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            muxed.replace(output)
        print(json.dumps({"type": "result", "result": plan}, ensure_ascii=False), flush=True)
        return
    masks = np.zeros(frames.shape[:3], dtype=np.uint8)
    indexes = [i for i in range(len(frames)) if any(r["fill"] == "auto" and r["start"] <= i / 24 < r["end"] for r in regions)]
    total_mask_frames = len(indexes) + sum(round((r["end"] - r["start"]) * 24) for r in regions if r["fill"] == "crop")
    completed_mask_frames = 0

    def report(percent, message, count):
        fraction = max(0, min(1, (percent - 82) / 6))
        value = 10 + round(80 * (completed_mask_frames + count * fraction) / max(1, total_mask_frames))
        print(json.dumps({"type": "progress", "percent": value, "message": message}, ensure_ascii=False), flush=True)

    if indexes:
        masks[indexes] = extract_quality_masks(frames[indexes], lambda percent, message: report(percent, message, len(indexes)))
        completed_mask_frames += len(indexes)
    for region in regions:
        if region["fill"] != "crop":
            continue
        import math

        import cv2

        left, top, right, bottom = region["box"]
        height, width = frames.shape[1:3]
        left, top = int(left * width), int(top * height)
        right, bottom = math.ceil(right * width), math.ceil(bottom * height)
        first, last = round(region["start"] * 24), round(region["end"] * 24)
        crop_masks = extract_quality_masks(frames[first:last, top:bottom, left:right],
            lambda percent, message, count=last-first: report(percent, "局部精细轮廓 · " + message, count))
        for index, crop_mask in enumerate(crop_masks, first):
            masks[index, top:bottom, left:right] = cv2.resize(crop_mask, (right-left, bottom-top))
        completed_mask_frames += last-first
    edited, masks, stats = neutralize(frames, masks, regions)
    np.savez_compressed(directory / "masks.npz", masks=masks)
    ffmpeg = find_tool(ROOT, "ffmpeg")
    encode_video(edited, directory / "region.mp4", ffmpeg)
    preview = frames.copy()
    selected = masks > 0
    preview[selected] = (frames[selected].astype(np.float32) * .4 + np.array([30, 220, 90]) * .6).astype(np.uint8)
    encode_video(preview, directory / "preview.mp4", ffmpeg)
    print(json.dumps({"type": "result", "result": {"duration": len(frames) / 24, "regions": regions, "stats": stats,
                                               "missing_frames": sum(r["missing_frames"] for r in stats)}}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
