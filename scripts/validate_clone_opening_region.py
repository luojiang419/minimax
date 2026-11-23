"""片头演员区域去外观参考实验；独立生成，不修改产品输入与旧素材。"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import library
from app.clone_center import GPU_LOCK
from app.clone_depth_runtime import find_tool
from app.config import COMFY_INPUT_DIR
from app.h3_workflow import duration_to_frame_length
from app.job_store import JobStore
from app.jobs import JobManager
from app.library import WorkLibrary
from app.process_lock import InterProcessLock

OUT = ROOT / "outputs/clone-identity-experience/opening-region"


def prepare():
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw

    from tools.clone_depth.worker.quality_person_mask import extract_quality_masks

    OUT.mkdir(parents=True, exist_ok=True)
    clip = ROOT / "outputs/clone-identity-experience/opening-round4/tasks/52075aa4f82545d484ae5fe178640021/clip.mp4"
    cap = cv2.VideoCapture(str(clip))
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(cv2.resize(frame, (512, 384)), cv2.COLOR_BGR2RGB))
    cap.release()
    frames = np.stack(frames)
    # 本案例的镜头区域人工标定：只处理舞台演员，观众近景保持原样。
    # 每帧由BiRefNet提取形状，框仅限制演员选择，不把整个矩形涂成遮罩。
    regions = [
        {"start": 0, "end": 11 / 24, "box": [205, 140, 330, 375]},
        {"start": 11 / 24, "end": 20 / 24, "box": [200, 0, 430, 384]},
        {"start": 33 / 24, "end": 46 / 24, "box": [225, 225, 300, 340]},
        {"start": 46 / 24, "end": 2, "box": [165, 70, 370, 384]},
    ]
    indexes = [i for i in range(len(frames)) if any(r["start"] <= i / 24 < r["end"] for r in regions)]
    os.environ["SHIYIN_VIDEO_DEPTH_MODEL_ROOT"] = str(ROOT / "models/clone/depth")
    with InterProcessLock(GPU_LOCK, 7200):
        masks = extract_quality_masks(frames[indexes], lambda percent, message: print(percent, message, flush=True))
    edited = frames.copy()
    all_masks = np.zeros(frames.shape[:3], np.uint8)
    for i, mask in zip(indexes, masks):
        region = next(r for r in regions if r["start"] <= i / 24 < r["end"])
        left, top, right, bottom = region["box"]
        selected = np.zeros_like(mask)
        selected[top:bottom, left:right] = mask[top:bottom, left:right]
        # 模糊边缘和衣服纹理仍会复制身份；只保存人体轮廓和运动轨迹。
        selected = cv2.dilate((selected > 60).astype(np.uint8), np.ones((3, 3), np.uint8))
        all_masks[i] = selected * 255
        edited[i][selected > 0] = (128, 128, 128)
    np.savez_compressed(OUT / "masks.npz", masks=all_masks)
    (OUT / "regions.json").write_text(json.dumps({"canvas": [512, 384], "fps": 24, "regions": regions, "mask": "BiRefNet", "manual_case_regions": True}, indent=2), encoding="utf-8")
    times = [.25, .65, 1.1, 1.7]
    sheet = Image.new("RGB", (1024, 4 * 414), (20, 20, 20))
    for row, timestamp in enumerate(times):
        index = int(timestamp * 24)
        sheet.paste(Image.fromarray(frames[index]), (0, row * 414 + 30))
        sheet.paste(Image.fromarray(edited[index]), (512, row * 414 + 30))
        ImageDraw.Draw(sheet).text((10, row * 414 + 5), f"source vs identity-neutralized reference @ {timestamp:.2f}s", fill="white")
    sheet.save(OUT / "reference-review.jpg", quality=95)
    raw = OUT / "neutralized-raw.mp4"
    writer = cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*"mp4v"), 24, (512, 384))
    for frame in edited:
        writer.write(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
    writer.release()
    reference = COMFY_INPUT_DIR / "h3_refs/clone-opening-region-reference.mp4"
    subprocess.run([find_tool(ROOT, "ffmpeg"), "-v", "error", "-y", "-i", str(raw), "-vf", "tpad=stop_mode=clone:stop_duration=1", "-frames:v", str(duration_to_frame_length(2)), "-an", "-c:v", "libx264", "-crf", "0", str(reference)], check=True)
    return reference


def export_result():
    result = json.loads((OUT / "result.json").read_text(encoding="utf-8"))
    if result["status"] != "done":
        raise RuntimeError("区域实验尚未完成")
    data = json.loads((OUT / "request.json").read_text(encoding="utf-8"))
    from urllib.parse import unquote

    generated = ROOT / "outputs/web" / Path(unquote(result['output'])).name
    result_path = OUT / "result.mp4"
    subprocess.run([find_tool(ROOT, "ffmpeg"), "-v", "error", "-y", "-i", str(generated), "-t", "2", "-map", "0:v", "-an", "-c:v", "libx264", "-crf", "18", "-movflags", "+faststart", str(result_path)], check=True)
    (OUT / "evidence.json").write_text(json.dumps({
        "baseline_id": "c85a131d65d34c8facf137d1c64e964f", "tested_duration": 2,
        "task_id": result['job_id'], "reference_mode": "region_neutralized", "comparison_label": "本轮：演员区域参考",
        "source_clip": str(ROOT / "outputs/clone-identity-experience/opening-round4/tasks/52075aa4f82545d484ae5fe178640021/clip.mp4"),
        "result_path": str(result_path), "result": {"video": str(result_path)}, "original_output": result['output'],
        "manual_case_regions": True, "region_mask": "BiRefNet", "reference_images": data["reference_images"],
        "reference_videos": data["reference_videos"], "seed": 20261013, "steps": 20, "duration": 2,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def generate():
    evidence = json.loads((ROOT / "outputs/clone-identity-experience/source-reference-round3/evidence.json").read_text(encoding="utf-8"))
    prompt = """subject_definitions
<Subject 1> is the same man in <Picture 1>, <Picture 2> and <Picture 3>: short black hair, closed red puffer jacket with black shoulder panels, long sleeves, dark jeans and black shoes. The pictures give his identity and clothes only.
<Video 1> is the source performance with ONLY the selected stage performer's appearance removed to a neutral-gray shape. This is an edit placeholder, not a real gray character. The stage, sparks, spectators, motion and camera are the source to preserve.

summary
[video editing] The target video is an edited version of <Video 1>. Replace the moving neutral-gray performer with <Subject 1> throughout the two-second clip. Preserve the original stage, sparks, spectators, airborne action, camera distance and cuts.

retention_analysis
<Subject 1>: fully_preserved — his complete identity, red-and-black jacket, trousers and shoes transfer into every gray performer region.
<Video 1>: partially_preserved — keep the background, spectators, motion and framing; replace ONLY the neutral-gray stage performer with <Subject 1>. Never render a gray silhouette or use the reference-photo background.

detailed_description
[Shot 1] In the wide stage shot, <Subject 1> is behind the falling sparks at the exact position and scale of the gray performer, already dressed in his red-and-black jacket. Follow the source movement and occlusion.
[Shot 2] At 00:00.458, <Subject 1> is airborne in side view, both feet lifted from the stage and knees bent. His entire red-and-black jacket, body, trousers and shoes replace the gray performer while keeping its trajectory and framing. This is a jump, not sitting or standing.
[Shot 3] At 00:00.833, retain the unmasked female spectator's reaction close-up unchanged. She is not <Subject 1>.
[Shot 4] At 00:01.375, preserve the wide stage view and all spectators. <Subject 1> occupies only the small gray stage performer region, keeping the original motion and source screen size.
[Shot 5] At 00:01.917, retain the source side view and movement of <Subject 1>. End at the corresponding source pose. No inserted studio shot, extra person or new cut.

overall_soundscape
Stage ambience and sparks, no speech.

non_diegetic_music
N/A"""
    data = {"mode": "references", "reference_model": "ref2va", "prompt": prompt, "reference_images": evidence["reference_images"],
            "reference_videos": ["h3_refs/clone-opening-region-reference.mp4"], "resolution": "0.2MP 4:3 - 512x384", "duration": 2, "steps": 20, "seed": 20261013}
    (OUT / "request.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    library.WORK_LIBRARY_FILE = OUT / "library.json"
    jobs = JobManager(store=JobStore(OUT / "jobs.sqlite3"), library=WorkLibrary(), migrate_legacy=False)
    try:
        # JobManager 已在执行线程获取GPU锁；外层重复获取会阻塞本任务。
        job = jobs.create(data)
        previous = None
        while True:
            job = jobs.get(job.id)
            state = [job.id, job.status, job.progress, job.message]
            if previous != state:
                print(json.dumps(state, ensure_ascii=False), flush=True)
                previous = state
            if job.status in {"done", "error", "canceled"}:
                (OUT / "result.json").write_text(json.dumps({"job_id": job.id, "status": job.status, "output": job.output, "error": job.error}, ensure_ascii=False, indent=2), encoding="utf-8")
                if job.status != "done":
                    raise RuntimeError(job.error)
                export_result()
                break
            time.sleep(1)
    finally:
        jobs._executor.shutdown(wait=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--export-only", action="store_true")
    args = parser.parse_args()
    if args.export_only:
        export_result()
    elif args.generate:
        generate()
    else:
        prepare()
