"""以独立任务目录验证正式 CloneManager 深度管线，不重启现有服务。"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.clone_center import CloneManager, probe


class IdleBackend:
    def probe(self):
        return {"ready": False}


class ValidationJobs:
    _comfy = IdleBackend()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--duration", type=float, default=5)
    parser.add_argument("--model", choices=["small", "base"], default="small")
    args = parser.parse_args()
    source = args.source.resolve()
    manager = CloneManager(ValidationJobs(), lambda value: value, root=args.output.resolve())
    asset_id = "a" * 32
    folder = manager.folder(asset_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "asset.json").write_text(json.dumps({"id": asset_id, "kind": "video", "file": str(source), **probe(source)}), encoding="utf-8")
    try:
        task = manager.submit("depth", {"source_id": asset_id, "start": 0, "end": args.duration, "depth_mode": "portrait", "depth_model": args.model})
        previous = None
        while True:
            task = manager.get(task["id"])
            status = (task["status"], task["percent"], task["message"])
            if status != previous:
                print(json.dumps({"id": task["id"], "status": status}, ensure_ascii=False), flush=True)
                previous = status
            if task["status"] in {"done", "error", "canceled"}:
                break
            time.sleep(1)
        if task["status"] != "done":
            raise RuntimeError(task["message"])
        metadata = task["result"]["metadata"]
        assert metadata["model"]["key"] == f"vda_{args.model}_fp16_relative"
        assert not metadata["personSegmentation"]["enabled"]
        assert metadata["input"]["sourceResolutionPreserved"]
        assert metadata["input"]["processedFrames"] == int(args.duration * 24)
        print(json.dumps(task["result"], ensure_ascii=False), flush=True)
    finally:
        manager.executor.shutdown(wait=True)


if __name__ == "__main__":
    main()
