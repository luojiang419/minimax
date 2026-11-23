"""用隔离后端验证工作台显存保护，保存成片、峰值和任务历史；不改生产任务库。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image

from app.comfy_client import ComfyClient, ComfyError
from app.job_store import JobStore
from app.jobs import JobManager
from scripts.validate_h3_vram_profiles import (
    BASE_URL,
    COMFY_DIR,
    INPUT_DIR,
    gpu_used_mib,
    start_backend,
    stop_backend,
    wait_for_vram_release,
)


class ValidationClient(ComfyClient):
    def ensure_running(self):
        if not self.probe()["ready"]:
            raise ComfyError("隔离验证后端未就绪")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=("all", "text-budget", "image-reference", "keyframes"), default="all")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs/workbench-memory-validation")
    options = parser.parse_args()
    output = options.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    baseline = gpu_used_mib()
    backend = None
    manager = None
    results = {"baseline_mib": baseline, "cases": []}
    args = argparse.Namespace(comfy_dir=COMFY_DIR, input_dir=None, extra_model_paths=None)
    try:
        backend = start_backend(output / "comfy.log", args)
        client = ValidationClient()
        client.base_url = BASE_URL
        manager = JobManager(store=JobStore(output / "validation.sqlite3"), library=Mock(), migrate_legacy=False)
        manager._comfy = client
        ref = INPUT_DIR / "h3_refs/workbench-memory-validation.png"
        ref.parent.mkdir(parents=True, exist_ok=True)
        # 独立合成测试素材，无用户图片。
        Image.new("RGB", (352, 608), (70, 120, 180)).save(ref)
        cases = [
            {"name": "text-budget", "mode": "keyframes", "duration": 6.04,
             "resolution": "0.8MP 16:9 - 1216x672"},
            {"name": "image-reference", "mode": "references", "duration": 1,
             "resolution": "0.4MP 16:9 - 864x480", "reference_images": ["h3_refs/" + ref.name]},
            {"name": "keyframes", "mode": "keyframes", "duration": 1,
             "resolution": "0.2MP 16:9 - 608x352", "first_frame": "h3_refs/" + ref.name},
        ]
        cases = [case for case in cases if options.case in ("all", case["name"])]
        with patch("app.jobs.WEB_OUTPUT_DIR", output), \
                patch("app.jobs.acceleration_mode", return_value="standard"), \
                patch("app.jobs.nsfw_enabled", return_value=False):
            for case in cases:
                job = manager.create({"prompt": "A paper boat floats gently on calm blue water, soft daylight.",
                                      "steps": 4, "seed": 42, **case})
                started = time.monotonic()
                peak = baseline or 0
                last_message = None
                while job.status in {"queued", "running"}:
                    peak = max(peak, gpu_used_mib() or 0)
                    message = (job.status, job.message)
                    if message != last_message:
                        print(case["name"], *message, flush=True)
                        last_message = message
                    if time.monotonic() - started > 1500:
                        manager.cancel(job.id)
                        raise RuntimeError("单项验证超过 25 分钟，已取消")
                    time.sleep(2)
                item = {"name": case["name"], "peak_mib": peak, "seconds": time.monotonic()-started,
                        "job": asdict(job)}
                results["cases"].append(item)
                (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                print(case["name"], job.status, "peak_mib", peak, flush=True)
                if job.status != "done":
                    raise RuntimeError(job.error or job.message)
    finally:
        if manager:
            active = [job for job in manager._jobs.values() if job.status in {"queued", "running"}]
            for job in active:
                manager.cancel(job.id)
            if active and backend:
                stop_backend(backend)
                backend = None
            # done 状态早于任务 finally 的缓存清理；先等执行器退出，再关闭后端。
            manager._executor.shutdown(wait=True, cancel_futures=True)
        if backend:
            stop_backend(backend)
        results["released_mib"] = wait_for_vram_release(baseline)
        (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print("validation results:", output / "results.json", flush=True)


if __name__ == "__main__":
    main()
