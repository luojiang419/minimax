"""隔离任务历史，验证真实 H3 轻量克隆且禁止调用辅助推理 worker。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import library  # noqa: E402
from app.clone_center import CloneManager, probe  # noqa: E402
from app.job_store import JobStore  # noqa: E402
from app.jobs import JobManager  # noqa: E402


def export_contact_sheet(source, generated, start, duration, destination):
    captures = [cv2.VideoCapture(str(path)) for path in (source, generated)]
    rows = []
    try:
        for second in np.linspace(0, max(0, duration - 1 / 24), 6):
            frames = []
            for index, capture in enumerate(captures):
                capture.set(cv2.CAP_PROP_POS_MSEC, (second + (start if index == 0 else 0)) * 1000)
                ok, frame = capture.read()
                if not ok:
                    raise RuntimeError("对照抽帧失败")
                frame = cv2.resize(frame, (512, 384))
                cv2.putText(frame, f"{'Source' if index == 0 else 'Lightweight'} {second:.3f}s", (12, 28),
                            cv2.FONT_HERSHEY_SIMPLEX, .7, (255, 255, 255), 2)
                frames.append(frame)
            rows.append(np.concatenate(frames, axis=1))
        if not cv2.imwrite(str(destination), np.concatenate(rows, axis=0)):
            raise RuntimeError("无法保存对照图")
    finally:
        for capture in captures:
            capture.release()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="已有克隆视频资产 ID")
    parser.add_argument("--image", required=True, action="append", help="同一人物的已有图片资产 ID，可重复")
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--end", type=float, default=2)
    parser.add_argument("--seed", type=int, default=20261013)
    args = parser.parse_args()
    out = ROOT / "outputs/clone-lightweight-validation/generation"
    out.mkdir(parents=True, exist_ok=True)
    commands = []
    source_ids = {args.source, *args.image}

    class ValidationManager(CloneManager):
        def folder(self, task_id):
            path = super().folder(task_id)
            return ROOT / "outputs/clone" / task_id if task_id in source_ids else path

        def run_command(self, task_id, command, env=None):
            if any("clone_worker.py" in str(part) or "clone_region_worker.py" in str(part) for part in command):
                raise RuntimeError("轻量克隆不得启动辅助推理 worker")
            commands.append([str(part) for part in command])
            return super().run_command(task_id, command, env)

    library.WORK_LIBRARY_FILE = out / "library.json"
    jobs = JobManager(store=JobStore(out / "jobs.sqlite3"), migrate_legacy=False)
    manager = ValidationManager(jobs, lambda data: data, root=out / "tasks")
    try:
        current_queue = jobs._comfy._get_json("/queue")
        if current_queue.get("queue_running") or current_queue.get("queue_pending"):
            raise RuntimeError("本机生成器当前有任务，请在空闲时运行隔离验证")
        task = manager.submit("generate", {
            "reference_mode": "prompt_video", "generation_goal": "replace",
            "source_id": args.source, "start": args.start, "end": args.end,
            "people": [{"track_id": 1, "position": "center", "images": args.image}],
            "auto_prompt": True, "upscale": False, "steps": 20,
            "seed": str(args.seed), "resolution": "0.2MP 4:3 - 512x384",
        })
        print("TASK", task["id"], flush=True)
        previous = None
        while True:
            current = manager.get(task["id"])
            state = (current["status"], current.get("phase"), current["percent"], current["message"])
            if state != previous:
                print(json.dumps(state, ensure_ascii=False), flush=True)
                previous = state
            if current["status"] in {"done", "error", "canceled"}:
                report = {"task": current, "commands": commands}
                if current["status"] == "done":
                    result = ROOT / "outputs/web" / Path(current["result"]["video"]).name
                    report["video_probe"] = probe(result)
                    report["h3_job"] = vars(jobs.get(current["h3_job_id"]))
                    source = manager.asset(args.source, "video")
                    export_contact_sheet(manager.folder(args.source) / source["file"], result,
                                         args.start, args.end - args.start, out / "comparison.jpg")
                (out / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                if current["status"] != "done":
                    raise RuntimeError(current["message"])
                print(current["result"]["video"], flush=True)
                break
            time.sleep(1)
    finally:
        manager.executor.shutdown(wait=True)
        jobs._executor.shutdown(wait=True)


if __name__ == "__main__":
    main()
