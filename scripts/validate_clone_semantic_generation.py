"""独立任务记录验证最新克隆管线；真实Qwen/H3/超分，无模拟生成。"""

import argparse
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20260929)
    parser.add_argument("--steps", type=int, default=12)
    args = parser.parse_args()
    out = ROOT / "outputs/clone-reference-semantics/generation"
    out.mkdir(parents=True, exist_ok=True)
    baseline = json.loads(
        (ROOT / "outputs/clone/5db52c5c861f48fe81c63c28a40566f2/task.json").read_text(
            encoding="utf-8"
        )
    )
    payload = baseline["request"]
    payload.pop("prompt", None)
    payload.update(auto_prompt=True, seed=str(args.seed), steps=args.steps, upscale=True)
    source_ids = {
        payload["depth_id"],
        *(asset for person in payload["people"] for asset in person["images"]),
    }

    class ValidationManager(CloneManager):
        def folder(self, task_id):
            path = super().folder(task_id)
            return ROOT / "outputs/clone" / task_id if task_id in source_ids else path

    library.WORK_LIBRARY_FILE = out / "library.json"
    jobs = JobManager(store=JobStore(out / "jobs.sqlite3"), migrate_legacy=False)
    manager = ValidationManager(jobs, lambda data: data, root=out / "tasks")
    depth = json.loads(
        (ROOT / "outputs/clone" / payload["depth_id"] / "task.json").read_text(
            encoding="utf-8"
        )
    )
    manager.tasks[depth["id"]] = depth
    task = manager.submit("generate", payload)
    print("TASK", task["id"], flush=True)
    previous = None
    try:
        while True:
            current = manager.get(task["id"])
            state = (
                current["status"],
                current.get("phase"),
                current["percent"],
                current["message"],
            )
            if state != previous:
                print(json.dumps(state, ensure_ascii=False), flush=True)
                previous = state
            if current["status"] in {"done", "error", "canceled"}:
                (out / f"result-{args.seed}.json").write_text(
                    json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8"
                )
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
