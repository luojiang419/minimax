"""从已有异常请求进行隔离 GPU 验证；正式数据库与队列保持不变。"""

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-job", required=True)
    parser.add_argument("--port", type=int, default=8189)
    parser.add_argument("--count", type=int, default=2)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    target = root / ".tmp/h3-stall-validation"
    target.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(root))
    os.environ["MINIMAX_COMFY_PORT"] = str(args.port)
    os.environ["MINIMAX_COMFY_OUTPUT_DIR"] = str(target / "comfy")
    os.environ["MINIMAX_JOB_DATABASE_FILE"] = str(target / f"jobs-{int(time.time())}.sqlite3")
    with sqlite3.connect((root / "outputs/jobs.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM jobs WHERE id=?", (args.source_job,)).fetchone()
        if row is None:
            raise RuntimeError("找不到源任务")
        request = dict(row)
    for key in ("reference_images", "reference_videos", "reference_audios"):
        request[key] = json.loads(request.pop(key + "_json"))
    request["reference_model"] = "ref2va"
    request["depth_control"] = bool(request.get("depth_control"))

    from app import comfy_client, jobs
    from app.job_store import JobStore
    comfy_client.WEB_OUTPUT_DIR = target / "web"
    jobs.WEB_OUTPUT_DIR = target / "web"

    class ValidationLibrary:
        def add(self, item):
            pass

    manager = jobs.JobManager(store=JobStore(), library=ValidationLibrary(), migrate_legacy=False)
    events = []
    release = manager._comfy.release_cache_between_jobs
    def measured_release():
        started = time.monotonic()
        result = release()
        stats = manager._comfy._get_json("/system_stats")
        events.append({"event": "cache_completed", "at": time.time(),
                       "seconds": time.monotonic() - started, "devices": stats["devices"]})
        print(json.dumps(events[-1], ensure_ascii=False), flush=True)
        return result
    manager._comfy.release_cache_between_jobs = measured_release
    results = []
    stage_messages = set()
    try:
        submitted = [manager.create({**request, "seed": int(request["seed"]) + index})
                     for index in range(args.count)]
        seen = {}
        deadline = time.monotonic() + args.count * 1200
        while time.monotonic() < deadline:
            completed = True
            for submitted_job in submitted:
                job = manager.get(submitted_job.id)
                signature = (job.status, job.message, job.progress)
                if seen.get(job.id) != signature:
                    if "编码" in job.message and "处理中" in job.message:
                        stage_messages.add(job.message)
                    print(json.dumps({"id": job.id, "status": job.status,
                                      "message": job.message, "progress": job.progress}, ensure_ascii=False), flush=True)
                    seen[job.id] = signature
                if job.status in {"queued", "running"}:
                    completed = False
            if completed:
                break
            time.sleep(2)
        else:
            raise RuntimeError("隔离生成验证超时")
        manager._executor.shutdown(wait=True)
        for submitted_job in submitted:
            job = manager.get(submitted_job.id)
            results.append({"id": job.id, "status": job.status, "error": job.error,
                            "elapsed_seconds": job.elapsed_seconds, "output": job.output})
        if any(result["status"] != "done" for result in results):
            raise RuntimeError("真实生成未全部成功")
        if len(events) != args.count:
            raise RuntimeError("后端缓存清理次数不符")
        if not stage_messages:
            raise RuntimeError("未观察到内部编码阶段事件")
    finally:
        for job in list(manager._jobs.values()):
            if job.status in {"queued", "running"}:
                manager.cancel(job.id)
        manager._executor.shutdown(wait=True, cancel_futures=True)
        if manager._comfy._process is not None:
            manager._comfy._stop_exclusive_local_backend()
        (target / "result.json").write_text(json.dumps({"source_job": args.source_job,
            "results": results, "cleanup": events, "stage_messages": sorted(stage_messages)}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"GPU 生成、阶段诊断与缓存清理验证通过：{args.count} 条", flush=True)


if __name__ == "__main__":
    main()
