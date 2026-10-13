"""用同一视频/多视图隔离实测深度或原片参考链路，并导出同时间对照。"""

import argparse
import copy
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import library
from app.clone_center import CloneManager
from app.job_store import JobStore
from app.jobs import JobManager
from app.library import WorkLibrary


def inspect_result(out, previous=None):
    """同时间抽帧、候选切镜和三屏视频用于人工验收；不伪造身份识别分数。"""
    import re
    import subprocess

    import cv2
    from PIL import Image, ImageDraw, ImageFont

    evidence = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
    baseline = json.loads((ROOT / "outputs/clone" / evidence["baseline_id"] / "task.json").read_text(encoding="utf-8"))
    clip = Path(evidence["source_clip"]) if evidence.get("source_clip") else out / "tasks" / (evidence.get("depth_id") or evidence["task_id"]) / "clip.mp4"
    paths = [clip, ROOT / "outputs/web" / Path(baseline["result"]["original_video"]).name,
             Path(evidence["result_path"]) if evidence.get("result_path") else ROOT / "outputs/web" / Path(evidence["result"]["video"]).name]
    labels = ["参考原片", "旧结果：原片语义参考", evidence.get("comparison_label") or ("本轮：原片语义参考" if evidence.get("reference_mode") == "source_video" else "新结果：深度人物替换")]
    if previous:
        prior = json.loads((previous / "evidence.json").read_text(encoding="utf-8"))
        paths.insert(2, Path(prior["result_path"]) if prior.get("result_path") else ROOT / "outputs/web" / Path(prior["result"]["video"]).name)
        labels.insert(2, "上轮：演员区域参考" if prior.get("reference_mode") in {"region_neutralized", "region_video"}
                      else "上轮：原片参考" if prior.get("reference_mode") == "source_video" else "上轮：深度参考")
    times = [.2, .65, 1.05, 1.6, 2.6, 3.6, 5, 7]
    duration = float(evidence["tested_duration"])
    if duration < 7.1:
        times = [duration * fraction for fraction in (.065, .125, .23, .325, .4, .55, .775, .95)]
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
    media = []
    sheets = [Image.new("RGB", (512 * len(paths), 4 * 290), (24, 24, 24)) for _ in range(2)]
    for column, path in enumerate(paths):
        cap = cv2.VideoCapture(str(path))
        fps, frames = cap.get(cv2.CAP_PROP_FPS), int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cuts = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-vf", "select='gt(scene,0.18)',showinfo", "-an", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
        media.append({"label": labels[column], "path": str(path), "fps": fps, "frames": frames,
                      "sample_times": times,
                      "duration": frames / fps, "candidate_cut_times": [float(s) for s in re.findall(r"pts_time:([\d.]+)", cuts.stderr)]})
        for row, timestamp in enumerate(times):
            cap.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError(f"无法抽取 {path} 的 {timestamp} 秒画面")
            image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).resize((336, 252))
            sheet = sheets[row // 4]
            sheet.paste(image, (column * 512 + 88, (row % 4) * 290 + 34))
            ImageDraw.Draw(sheet).text((column * 512 + 10, (row % 4) * 290 + 5), f"{labels[column]} · {timestamp:.2f}s", font=font, fill="white")
        cap.release()
    for index, sheet in enumerate(sheets, 1):
        sheet.save(out / f"comparison-{index}.jpg", quality=95)
    (out / "media-measurements.json").write_text(json.dumps(media, ensure_ascii=False, indent=2), encoding="utf-8")
    header = Image.new("RGB", (512 * len(paths), 48), (24, 24, 24))
    for index, label in enumerate(labels):
        ImageDraw.Draw(header).text((index * 512 + 14, 12), label, font=font, fill="white")
    header.save(out / "comparison-header.png")
    command = ["ffmpeg", "-v", "error", "-y"]
    for path in paths:
        command += ["-i", str(path)]
    graph = "".join(f"[{index}:v]fps=24,scale=512:384,setsar=1[v{index}];" for index in range(len(paths)))
    graph += "".join(f"[v{index}]" for index in range(len(paths)))
    graph += f"hstack=inputs={len(paths)},pad=iw:ih+48:0:48[main];[main][{len(paths)}:v]overlay=0:0:shortest=1[v]"
    command += ["-loop", "1", "-i", str(out / "comparison-header.png"), "-filter_complex", graph,
                "-map", "[v]", "-an", "-t", str(media[-1]["duration"]), "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out / "comparison.mp4")]
    subprocess.run(command, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", default="c85a131d65d34c8facf137d1c64e964f")
    parser.add_argument("--duration", type=float, default=4)
    parser.add_argument("--inspect-only", action="store_true")
    parser.add_argument("--compare-with", type=Path)
    parser.add_argument("--control-strength", type=float, default=1.0)
    parser.add_argument("--reference-mode", choices=("extracted_depth", "source_video"), default="extracted_depth")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/clone-identity-experience")
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    if args.inspect_only:
        inspect_result(out, args.compare_with)
        return
    baseline = json.loads((ROOT / "outputs/clone" / args.baseline / "task.json").read_text(encoding="utf-8"))
    original = baseline["request"]
    source_ids = {original["source_id"], *(a for p in original["people"] for a in p["images"])}

    class ValidationManager(CloneManager):
        def folder(self, task_id):
            path = super().folder(task_id)
            return ROOT / "outputs/clone" / task_id if task_id in source_ids else path

    library.WORK_LIBRARY_FILE = out / "library.json"
    jobs = JobManager(store=JobStore(out / "jobs.sqlite3"), library=WorkLibrary(), migrate_legacy=False)
    manager = ValidationManager(jobs, lambda data: data, root=out / "tasks")

    def wait(task):
        previous = None
        while True:
            current = manager.get(task["id"])
            status = [current["id"], current["status"], current.get("phase"), current.get("percent"), current.get("message")]
            if status != previous:
                print(json.dumps(status, ensure_ascii=False), flush=True)
                previous = status
            if current["status"] in {"done", "error", "canceled"}:
                (out / f"{current['kind']}-result.json").write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
                if current["status"] != "done":
                    raise RuntimeError(current["message"])
                return current
            time.sleep(1)

    try:
        end = min(original["end"], original["start"] + args.duration)
        depth = None
        if args.reference_mode == "extracted_depth":
            depth = wait(manager.submit("depth", {
                "source_id": original["source_id"], "start": original["start"], "end": end,
                "depth_mode": "portrait", "depth_model": "base", "remove_background": False,
            }))
        reference = {"generation_goal": "replace", "reference_mode": "extracted_depth", "depth_id": depth["id"]} if depth else {
            "generation_goal": "reference", "reference_mode": "source_video", "source_id": original["source_id"],
            "start": original["start"], "end": end, "depth_mode": "portrait",
        }
        people = [{k: copy.deepcopy(p[k]) for k in ("track_id", "position", "images")} for p in original["people"]]
        result = wait(manager.submit("generate", {
            **reference,
            "people": people, "resolution": original["resolution"], "steps": 20,
            "upscale": False, "auto_prompt": True, "seed": "20261013", "source_name": "人物替换体验验收",
            "control_strength": args.control_strength,
        }))
        job = jobs.get(result["h3_job_id"])
        (out / "evidence.json").write_text(json.dumps({
            "baseline_id": args.baseline, "tested_duration": depth["result"]["duration"] if depth else end - original["start"],
            "requested_duration": end - original["start"],
            "original_duration": original["end"] - original["start"], "depth_id": depth["id"] if depth else None,
            "reference_mode": args.reference_mode,
            "task_id": result["id"], "reference_images": list(job.reference_images),
            "reference_videos": list(job.reference_videos), "control_video": job.control_video,
            "depth_control": job.depth_control, "steps": job.steps, "result": result["result"],
            "control_strength": job.control_strength,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        manager.executor.shutdown(wait=True)
        jobs._executor.shutdown(wait=True)


if __name__ == "__main__":
    main()
