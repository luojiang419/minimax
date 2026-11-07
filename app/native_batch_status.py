"""Expose explicitly registered native batches as task records without resubmitting them."""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path


def task_records(root: Path, web_output: Path) -> list[dict]:
    registry = root / "config/native-batch-runs.json"
    try:
        runs = json.loads(registry.read_text(encoding="utf-8"))["runs"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    records = []
    for relative in runs:
        if not isinstance(relative, str):
            continue
        directory = (root / relative).resolve()
        if not directory.is_relative_to((root / "outputs/runtime").resolve()):
            continue
        try:
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            state = json.loads((directory / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        try:
            progress = json.loads((directory / "progress.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            progress = {}
        for index, spec in enumerate(manifest.get("groups", [])):
            label = spec["label"]
            entry = state.get("groups", {}).get(label, {})
            status = {"prepared": "queued", "failed": "error"}.get(entry.get("status"), entry.get("status", "queued"))
            if state.get("status") == "error" and status == "queued":
                status = "error"
            if status not in {"queued", "running", "done", "error", "canceled"}:
                status = "queued"
            graph = spec["graph"]
            reference = next(n["inputs"] for n in graph.values() if n["class_type"] == "MiniMaxH3ReferenceToVideo")
            images = [n["inputs"]["image"] for n in graph.values() if n["class_type"] == "LoadImage"]
            videos = [n["inputs"]["file"] for n in graph.values() if n["class_type"] == "LoadVideo"]
            identifier = str(uuid.uuid5(uuid.NAMESPACE_URL, str(directory) + "/" + label))
            steps_done = 0
            event = progress.get("event", {}).get("data", {})
            if progress.get("label") == label and event.get("prompt_id") == entry.get("prompt_id"):
                steps_done = int(event.get("value", 0)) if progress.get("event", {}).get("type") == "progress" else 0
            title = "人物替换最终版 · SHOT " + "/".join(f"{n:02d}" for n in spec["shots"])
            message = {"queued": f"等待单轮生成（第{index + 1}/{len(manifest['groups'])}组）", "running": "正在生成", "done": "分镜生成完成，等待全片回拼/复查", "error": "单轮任务停止，未自动重生成", "canceled": "已取消"}[status]
            if status == "running" and steps_done:
                message += f" · {steps_done}/50步"
            output = None
            if status == "done" and entry.get("file"):
                native = Path(entry["file"]).resolve()
                if native.is_relative_to(directory) and native.is_file():
                    destination = web_output / ("dancer276-final50-" + label + ".mp4")
                    if not destination.exists():
                        try:
                            os.link(native, destination)
                        except FileExistsError:
                            pass
                        except OSError:
                            continue
                    output = "/outputs/" + destination.name
            now = time.time()
            records.append({
                "id": identifier, "status": status, "message": message,
                "created_at": state["started_at"] + (len(manifest["groups"]) - index) * .001,
                "updated_at": now, "started_at": entry.get("started_at"),
                "completed_at": entry.get("finished_at"), "elapsed_seconds": entry.get("elapsed_seconds"),
                "output": output, "error": entry.get("error") or (state.get("error") if status == "error" else None),
                "mode": "references", "prompt": reference["prompt"], "user_brief": title,
                "resolution": "1.0MP 16:9 - 1376x768", "requested_resolution": "1.0MP 16:9 - 1376x768",
                "duration": reference["length"] / 24, "steps": 50,
                "seed": next((n["inputs"].get("noise_seed") for n in graph.values() if n["class_type"] == "RandomNoise"), None),
                "reference_images": images, "reference_videos": videos, "reference_audios": [], "reference_model": "ref2va",
                "progress": round(steps_done * 2) if status == "running" else (100 if status == "done" else 0),
                "sampling_timing": {"completed_steps": steps_done, "total_steps": 50, "stage": "sample"} if steps_done else None,
                "prompt_plan": {"native_batch": True, "run": relative, "group": label, "comfy_prompt_id": entry.get("prompt_id"), "single_pass": True},
                "queue_position": index + 1 if status == "queued" else 0,
                "jobs_ahead": sum(state.get("groups", {}).get(x["label"], {}).get("status") != "done" for x in manifest["groups"][:index]),
                "run_seconds": max(0, now - entry["started_at"]) if status == "running" and entry.get("started_at") else None,
                "output_available": bool(output), "warning": None,
            })
    return records
