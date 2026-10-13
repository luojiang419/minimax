"""同一素材真实验收正式区域任务、生成链路与镜头恢复；使用隔离记录。"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import library
from app.clone_center import CloneManager, install_routes
from app.job_store import JobStore
from app.jobs import JobManager
from app.library import WorkLibrary

OUT = ROOT / "outputs/clone-identity-experience/region-integration"
SOURCE = "877fd7985ca24d7899368d3868a3794e"
PICTURE = "7ec1f8d1ab7a4064b29a44727f1d1650"


class ValidationManager(CloneManager):
    def folder(self, task_id):
        path = super().folder(task_id)
        return ROOT / "outputs/clone" / task_id if task_id in {SOURCE, PICTURE} else path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--crop", action="store_true")
    parser.add_argument("--track", action="store_true")
    parser.add_argument("--tail", action="store_true", help="只验证 8.083 秒后的硬切尾段")
    parser.add_argument("--duration", type=float, choices=(2, 6, 14), default=2)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    global OUT
    if args.output:
        OUT = args.output.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    library.WORK_LIBRARY_FILE = OUT / "library.json"
    jobs = JobManager(store=JobStore(OUT / "jobs.sqlite3"), library=WorkLibrary(), migrate_legacy=False)
    manager = ValidationManager(jobs, lambda data: data, root=OUT / "tasks")
    source_duration = float(manager.asset(SOURCE)["duration"])
    clip_start = 194 / 24 if args.tail else 0.0
    clip_end = source_duration if args.tail else min(args.duration, source_duration)
    clip_duration = clip_end - clip_start

    def wait(task):
        previous = None
        while True:
            current = manager.get(task["id"])
            state = [current["id"], current["status"], current.get("phase"), current.get("percent"), current.get("message")]
            if state != previous:
                print(json.dumps(state, ensure_ascii=False), flush=True)
                previous = state
            if current["status"] in {"done", "error", "canceled"}:
                (OUT / f"{current['kind']}-result.json").write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
                if current["status"] != "done":
                    raise RuntimeError(current["message"])
                return current
            time.sleep(1)

    try:
        if args.serve:
            import uvicorn
            from fastapi import FastAPI
            from fastapi.staticfiles import StaticFiles

            from app.config import WEB_DIR, WEB_OUTPUT_DIR

            app = FastAPI()
            install_routes(app, jobs, lambda data: data, manager=manager)
            app.mount("/outputs", StaticFiles(directory=WEB_OUTPUT_DIR), name="outputs")
            app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
            uvicorn.run(app, host="127.0.0.1", port=7871)
            return
        if args.generate:
            region = json.loads((OUT / "region-result.json").read_text(encoding="utf-8"))
            task = wait(manager.submit("generate", {
                "reference_mode": "region_video", "generation_goal": "replace", "region_id": region["id"], "region_confirmed": True,
                "source_id": SOURCE, "start": clip_start, "end": clip_end, "people": [{"images": [PICTURE], "position": "center", "track_id": 1}],
                "steps": 20, "seed": "20261013", "resolution": "0.2MP 4:3 - 512x384", "upscale": False, "auto_prompt": True,
                "source_name": "区域任务集成验证",
            }))
            (OUT / "evidence.json").write_text(json.dumps({"baseline_id": "c85a131d65d34c8facf137d1c64e964f", "tested_duration": clip_duration,
                "task_id": task["id"], "source_clip": str(manager.folder(region["id"]) / "clip.mp4"),
                "region_id": region["id"], "reference_mode": "region_video", "comparison_label": "本轮：区域替换与时间校正",
                "result": task["result"], "request": task["request"]}, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            if args.track:
                if args.tail:
                    regions = [
                        {"start": 75 / 24, "end": 113 / 24, "box": [.36, .02, .64, .99], "fill": "track"},
                        {"start": 113 / 24, "end": 117 / 24, "box": [.34, .01, .68, .99], "fill": "track", "prompt_cut": False},
                        {"start": 117 / 24, "end": 121 / 24, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                        {"start": 121 / 24, "end": 125 / 24, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                        {"start": 125 / 24, "end": 129 / 24, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                        {"start": 129 / 24, "end": 133 / 24, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                        {"start": 133 / 24, "end": clip_duration, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                    ]
                else:
                    regions = [
                    {"start": 2 / 24, "end": 11 / 24, "box": [.49, .57, .64, .99], "fill": "track"},
                    {"start": 11 / 24, "end": 20 / 24, "box": [.46, .05, .66, .98], "fill": "track"},
                    {"start": 33 / 24, "end": 46 / 24, "box": [.47, .54, .55, .75], "fill": "track"},
                    {"start": 46 / 24, "end": 2 if args.duration == 2 else 60 / 24, "box": [.39, .08, .59, .98], "fill": "track"},
                    ]
                if not args.tail and args.duration >= 6:
                    regions.extend([
                        {"start": 60 / 24, "end": 105 / 24, "box": [.28, 0, .72, .99], "fill": "track"},
                        {"start": 105 / 24, "end": 6 if args.duration == 6 else 242 / 30, "box": [.12, 0, .88, .99], "fill": "track"},
                    ])
                if not args.tail and args.duration == 14:
                    regions.extend([
                        {"start": 269 / 24, "end": 307 / 24, "box": [.36, .02, .64, .99], "fill": "track"},
                        {"start": 307 / 24, "end": 311 / 24, "box": [.34, .01, .68, .99], "fill": "track", "prompt_cut": False},
                        {"start": 311 / 24, "end": 315 / 24, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                        {"start": 315 / 24, "end": 319 / 24, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                        {"start": 319 / 24, "end": 323 / 24, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                        {"start": 323 / 24, "end": 327 / 24, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                        {"start": 327 / 24, "end": clip_end, "box": [.32, .02, .69, .99], "fill": "track", "prompt_cut": False},
                    ])
            else:
                regions = [
                    {"start": 2 / 24 if args.crop else 0, "end": 11 / 24, "box": [.38, .22, .66, .98] if args.crop else [205 / 512, 140 / 384, 330 / 512, 375 / 384], "fill": "crop" if args.crop else "box"},
                    {"start": 11 / 24, "end": 20 / 24, "box": [200 / 512, 0, 430 / 512, 1], "fill": "auto"},
                    {"start": 33 / 24, "end": 46 / 24, "box": [.43, .42, .63, .84] if args.crop else [225 / 512, 225 / 384, 300 / 512, 340 / 384], "fill": "crop" if args.crop else "box"},
                    {"start": 46 / 24, "end": 2, "box": [165 / 512, 70 / 384, 370 / 512, 1], "fill": "auto"},
                ]
            wait(manager.submit("region", {"source_id": SOURCE, "start": clip_start, "end": clip_end, "regions": regions}))
    finally:
        manager.executor.shutdown(wait=True)
        jobs._executor.shutdown(wait=True)


if __name__ == "__main__":
    main()
