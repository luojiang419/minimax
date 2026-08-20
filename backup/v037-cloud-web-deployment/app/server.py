from __future__ import annotations

import base64
import binascii
import re
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from uuid import uuid4

import psutil
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

from .config import COMFY_INPUT_DIR, OUTPUT_DIR, WEB_DIR, WEB_HOST, WEB_OUTPUT_DIR, WEB_PORT
from .h3_workflow import RESOLUTION_PRESETS
from .jobs import JobManager

WEB_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
REFERENCE_INPUT_DIR = COMFY_INPUT_DIR / "h3_refs"
REFERENCE_INPUT_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="MiniMax H3 Local Web")
jobs = JobManager()

app.mount("/assets", StaticFiles(directory=str(WEB_DIR)), name="assets")
app.mount("/outputs", StaticFiles(directory=str(WEB_OUTPUT_DIR)), name="outputs")

GPU_WARN_FREE_GB = 2.0
GPU_DANGER_FREE_GB = 1.0
GPU_WARN_UTIL_PERCENT = 70.0
GPU_DANGER_UTIL_PERCENT = 90.0
MEMORY_WARN_AVAILABLE_GB = 12.0
MEMORY_DANGER_AVAILABLE_GB = 6.0
COMPETITION_PROCESS_HINTS = {
    "lm studio": "LM Studio",
    "lmstudio": "LM Studio",
    "llama-server": "llama-server",
    "ollama": "Ollama",
    "quicklook": "QuickLook",
    "ffmpeg": "视频转码/预览工具",
    "davinci": "DaVinci Resolve",
    "resolve": "DaVinci Resolve",
    "premiere": "Adobe Premiere",
    "afterfx": "Adobe After Effects",
}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/config")
def config() -> dict:
    return {
        "resolutions": list(RESOLUTION_PRESETS.keys()),
        "defaults": {
            "resolution": "0.2MP 16:9 - 608x352",
            "duration": 2,
            "steps": 12,
        },
    }


@app.get("/api/status")
def status() -> dict:
    return jobs.status_summary()


@app.get("/api/resources")
def resources() -> dict:
    return _system_resources()


@app.get("/api/preflight")
def preflight() -> dict:
    return _generation_preflight()


@app.post("/api/comfy/free")
def free_comfy_cache() -> dict:
    try:
        return jobs.free_backend_cache()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/comfy/start")
def start_comfy() -> dict:
    try:
        return jobs.start_backend()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/generate")
def generate(payload: dict) -> dict:
    try:
        payload = _archive_api_reference_payload(payload)
        job = jobs.create(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return asdict(job)


@app.post("/api/generate-upload")
async def generate_upload(
    prompt: str = Form(...),
    mode: str = Form("keyframes"),
    resolution: str = Form("0.2MP 16:9 - 608x352"),
    duration: float = Form(2),
    steps: int = Form(12),
    seed: str = Form(""),
    first_frame: UploadFile | None = File(None),
    last_frame: UploadFile | None = File(None),
    reference_images: list[UploadFile] | None = File(None),
) -> dict:
    payload = {
        "mode": mode,
        "prompt": prompt,
        "resolution": resolution,
        "duration": duration,
        "steps": steps,
        "seed": seed,
    }
    if first_frame and first_frame.filename:
        payload["first_frame"] = await _save_reference_image(first_frame, "first")
    if last_frame and last_frame.filename:
        payload["last_frame"] = await _save_reference_image(last_frame, "last")
    saved_reference_images = []
    for image in reference_images or []:
        if image and image.filename:
            if len(saved_reference_images) >= 9:
                raise HTTPException(status_code=400, detail="多参考图最多支持 9 张")
            saved_reference_images.append(await _save_reference_image(image, "ref"))
    if saved_reference_images:
        payload["reference_images"] = saved_reference_images
    try:
        job = jobs.create(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return asdict(job)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    data = asdict(job)
    data.update(jobs.queue_details(job_id))
    if data.get("error"):
        data["error"] = data["error"].splitlines()[0]
    return data


@app.delete("/api/jobs/{job_id}")
def cancel_job(job_id: str) -> dict:
    job = jobs.cancel(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    return asdict(job)


@app.get("/api/works")
def works() -> dict:
    return {"items": jobs.list_works()}


@app.get("/api/videos")
def videos(offset: int = 0, limit: int = 100, order: str = "desc") -> dict:
    try:
        return jobs.list_videos(offset=offset, limit=limit, order=order)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/jobs")
def active_jobs() -> dict:
    return {"items": jobs.list_active_jobs()}


@app.delete("/api/works/{work_id}")
def delete_work(work_id: str) -> dict:
    if not jobs.delete_work(work_id):
        raise HTTPException(status_code=404, detail="作品不存在")
    return {"ok": True}


@app.get("/api/reference-input/{image_path:path}")
def reference_input(image_path: str) -> FileResponse:
    path = _resolve_reference_input(image_path)
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="参考图不存在")
    return FileResponse(path)


def _resolve_reference_input(image_path: str) -> Path:
    parts = Path(image_path).parts
    if not parts or parts[0] != "h3_refs":
        raise HTTPException(status_code=400, detail="参考图路径无效")
    if Path(image_path).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(status_code=400, detail="参考图路径无效")

    root = COMFY_INPUT_DIR.resolve()
    path = (COMFY_INPUT_DIR / image_path).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="参考图路径无效") from exc
    return path


def _archive_api_reference_payload(payload: dict) -> dict:
    archived = dict(payload)
    if "first_frame" in archived:
        archived["first_frame"] = _archive_api_reference_value(archived.get("first_frame"), "first")
    if "last_frame" in archived:
        archived["last_frame"] = _archive_api_reference_value(archived.get("last_frame"), "last")
    if "reference_images" in archived:
        raw_images = archived.get("reference_images")
        if raw_images in (None, ""):
            archived["reference_images"] = []
        elif not isinstance(raw_images, (list, tuple)):
            raise ValueError("多参考图参数格式不正确")
        else:
            if len(raw_images) > 9:
                raise ValueError("多参考图模式最多支持 9 张参考图")
            archived["reference_images"] = [
                image
                for image in (
                    _archive_api_reference_value(item, "ref")
                    for item in raw_images
                )
                if image
            ]
    return archived


def _archive_api_reference_value(value: Any, prefix: str) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, dict):
        filename = str(value.get("filename") or value.get("name") or f"{prefix}.png")
        content = value.get("data") or value.get("base64") or value.get("content")
        if not content:
            raise ValueError("API 参考图缺少 data/base64/content")
        if not value.get("filename") and not value.get("name") and str(content).startswith("data:image/"):
            filename = _data_url_filename(str(content), prefix)
        return _save_reference_bytes(_decode_image_payload(str(content), filename), filename, prefix)
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("data:image/"):
            filename = _data_url_filename(text, prefix)
            return _save_reference_bytes(_decode_image_payload(text, filename), filename, prefix)
        return _archive_existing_reference_path(text, prefix)
    raise ValueError("参考图参数格式不正确")


def _archive_existing_reference_path(image_path: str, prefix: str) -> str:
    normalized = unquote(image_path).strip().replace("\\", "/")
    normalized = re.sub(r"^/api/reference-input/", "", normalized)
    normalized = normalized.lstrip("/")
    if not normalized or ".." in normalized.split("/") or Path(normalized).is_absolute():
        raise ValueError("参考图文件名不安全")
    if not _is_supported_image_suffix(Path(normalized).suffix):
        raise ValueError("参考图只支持 png、jpg、jpeg、webp")

    source = (COMFY_INPUT_DIR / normalized).resolve()
    root = COMFY_INPUT_DIR.resolve()
    try:
        source.relative_to(root)
    except ValueError as exc:
        raise ValueError("参考图文件名不安全") from exc
    if not source.exists() or not source.is_file():
        raise ValueError("参考图文件不存在")

    if normalized.startswith("h3_refs/"):
        _verify_reference_file(source)
        return normalized

    target = _next_reference_target(Path(normalized).name, prefix)
    shutil.copyfile(source, target)
    _verify_reference_file(target, remove_invalid=True)
    return f"h3_refs/{target.name}"


def _decode_image_payload(content: str, filename: str) -> bytes:
    data = content.strip()
    if data.startswith("data:image/"):
        header, _, body = data.partition(",")
        if ";base64" not in header:
            raise ValueError("API 参考图 data URL 必须使用 base64")
        data = body
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"API 参考图 {filename} 不是有效 base64") from exc


def _data_url_filename(content: str, prefix: str) -> str:
    header = content.partition(",")[0]
    match = re.match(r"^data:image/(png|jpe?g|webp);base64$", header, re.IGNORECASE)
    if not match:
        raise ValueError("API 参考图 data URL 只支持 png、jpg、jpeg、webp")
    image_type = match.group(1).lower()
    suffix = ".jpg" if image_type in {"jpg", "jpeg"} else f".{image_type}"
    return f"{prefix}{suffix}"


def _save_reference_bytes(content: bytes, filename: str, prefix: str) -> str:
    suffix = Path(filename or "").suffix.lower() or ".png"
    if not _is_supported_image_suffix(suffix):
        raise ValueError("参考图只支持 png、jpg、jpeg、webp")
    if len(content) > 20 * 1024 * 1024:
        raise ValueError("参考图不能超过 20MB")
    target = _next_reference_target(filename, prefix)
    target.write_bytes(content)
    _verify_reference_file(target, remove_invalid=True)
    return f"h3_refs/{target.name}"


def _next_reference_target(filename: str, prefix: str) -> Path:
    suffix = Path(filename or "").suffix.lower() or ".png"
    if not _is_supported_image_suffix(suffix):
        raise ValueError("参考图只支持 png、jpg、jpeg、webp")
    return REFERENCE_INPUT_DIR / f"{prefix}_{uuid4().hex}{suffix}"


def _verify_reference_file(path: Path, remove_invalid: bool = False) -> None:
    if path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("参考图不能超过 20MB")
    try:
        with Image.open(path) as img:
            img.verify()
    except Exception as exc:
        if remove_invalid:
            path.unlink(missing_ok=True)
        raise ValueError("参考图不是有效图片") from exc


def _is_supported_image_suffix(suffix: str) -> bool:
    return suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}


async def _save_reference_image(upload: UploadFile, prefix: str) -> str:
    suffix = Path(upload.filename or "").suffix.lower()
    if not _is_supported_image_suffix(suffix):
        raise HTTPException(status_code=400, detail="参考图只支持 png、jpg、jpeg、webp")

    target = _next_reference_target(upload.filename or f"{prefix}.png", prefix)
    content = await upload.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="参考图不能超过 20MB")
    target.write_bytes(content)

    try:
        _verify_reference_file(target, remove_invalid=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return f"h3_refs/{target.name}"


def _system_resources() -> dict:
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(str(OUTPUT_DIR))
    return {
        "cpu": {"percent": round(psutil.cpu_percent(interval=None), 1)},
        "memory": {
            "percent": round(memory.percent, 1),
            "used_gb": round(memory.used / (1024**3), 1),
            "available_gb": round(memory.available / (1024**3), 1),
            "total_gb": round(memory.total / (1024**3), 1),
        },
        "disk": {
            "percent": round(disk.percent, 1),
            "used_gb": round(disk.used / (1024**3), 1),
            "total_gb": round(disk.total / (1024**3), 1),
        },
        "gpu": _gpu_resources(),
    }


def _gpu_resources() -> list[dict]:
    if not shutil.which("nvidia-smi"):
        return []
    command = [
        "nvidia-smi",
        "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=2, check=True)
    except (OSError, subprocess.SubprocessError):
        return []

    devices = []
    for line in result.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 5:
            continue
        name, utilization, memory_used, memory_total, temperature = parts
        try:
            used_mb = float(memory_used)
            total_mb = float(memory_total)
            memory_percent = (used_mb / total_mb * 100) if total_mb else 0
            devices.append(
                {
                    "name": name,
                    "percent": round(float(utilization), 1),
                    "memory_percent": round(memory_percent, 1),
                    "memory_used_gb": round(used_mb / 1024, 1),
                    "memory_free_gb": round((total_mb - used_mb) / 1024, 1),
                    "memory_total_gb": round(total_mb / 1024, 1),
                    "temperature": round(float(temperature), 1),
                }
            )
        except ValueError:
            continue
    return devices


def _generation_preflight() -> dict:
    resources = _system_resources()
    reasons: list[dict] = []

    gpu = (resources.get("gpu") or [None])[0]
    if gpu:
        free_gb = float(gpu.get("memory_free_gb") or 0)
        utilization = float(gpu.get("percent") or 0)
        if free_gb < GPU_DANGER_FREE_GB:
            reasons.append(
                {
                    "level": "danger",
                    "kind": "gpu_vram_low",
                    "message": f"GPU 空闲显存约 {free_gb:.1f}GB，H3 低显存换入换出可能明显变慢",
                }
            )
        elif free_gb < GPU_WARN_FREE_GB:
            reasons.append(
                {
                    "level": "warn",
                    "kind": "gpu_vram_low",
                    "message": f"GPU 空闲显存约 {free_gb:.1f}GB，若后端缓存较碎可能触发长等待",
                }
            )
        if utilization >= GPU_DANGER_UTIL_PERCENT:
            reasons.append(
                {
                    "level": "danger",
                    "kind": "gpu_busy",
                    "message": f"GPU 利用率 {utilization:.1f}%，当前可能有其他任务占用",
                }
            )
        elif utilization >= GPU_WARN_UTIL_PERCENT:
            reasons.append(
                {
                    "level": "warn",
                    "kind": "gpu_busy",
                    "message": f"GPU 利用率 {utilization:.1f}%，生成可能进入排队或慢路径",
                }
            )
    else:
        reasons.append(
            {
                "level": "warn",
                "kind": "gpu_unknown",
                "message": "未检测到 NVIDIA GPU 资源数据，无法提前判断显存风险",
            }
        )

    memory = resources.get("memory") or {}
    available_gb = float(memory.get("available_gb") or 0)
    if available_gb < MEMORY_DANGER_AVAILABLE_GB:
        reasons.append(
            {
                "level": "danger",
                "kind": "system_memory_low",
                "message": f"系统可用内存约 {available_gb:.1f}GB，DynamicVRAM 回退到内存时可能长时间等待",
            }
        )
    elif available_gb < MEMORY_WARN_AVAILABLE_GB:
        reasons.append(
            {
                "level": "warn",
                "kind": "system_memory_low",
                "message": f"系统可用内存约 {available_gb:.1f}GB，建议关闭无关大内存程序后再生成",
            }
        )

    competitors = _competition_processes()
    if competitors:
        names = _format_competition_names(competitors)
        reasons.append(
            {
                "level": "warn",
                "kind": "gpu_competition_process",
                "message": f"检测到可能竞争 GPU/显存的进程：{names}",
            }
        )

    level = _highest_risk_level(reasons)
    return {
        "ok": level == "ok",
        "level": level,
        "summary": _preflight_summary(level),
        "reasons": reasons,
        "actions": _preflight_actions(level),
        "competitors": competitors,
        "resources": resources,
    }


def _highest_risk_level(reasons: list[dict]) -> str:
    if any(reason.get("level") == "danger" for reason in reasons):
        return "danger"
    if any(reason.get("level") == "warn" for reason in reasons):
        return "warn"
    return "ok"


def _preflight_summary(level: str) -> str:
    if level == "danger":
        return "当前资源风险较高，继续生成可能出现明显慢速或长等待"
    if level == "warn":
        return "当前资源有轻微风险，继续生成通常可行但可能比平时更慢"
    return "当前资源状态正常，可以开始生成"


def _preflight_actions(level: str) -> list[str]:
    if level == "ok":
        return ["continue"]
    return ["continue", "cancel", "free_cache"]


def _competition_processes() -> list[dict]:
    found: dict[str, dict] = {}
    for item in _gpu_compute_processes() + _common_competition_processes():
        key = f"{item.get('pid')}:{item.get('label')}"
        found[key] = item
    return sorted(found.values(), key=lambda item: (str(item.get("label")), int(item.get("pid") or 0)))


def _format_competition_names(processes: list[dict]) -> str:
    counts: dict[str, int] = {}
    for item in processes:
        label = str(item.get("label") or item.get("name") or "未知进程")
        counts[label] = counts.get(label, 0) + 1
    names = []
    for label, count in sorted(counts.items()):
        names.append(f"{label} x{count}" if count > 1 else label)
    return "、".join(names[:4])


def _gpu_compute_processes() -> list[dict]:
    if not shutil.which("nvidia-smi"):
        return []
    command = [
        "nvidia-smi",
        "--query-compute-apps=pid,process_name,used_memory",
        "--format=csv,noheader,nounits",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=2, check=True)
    except (OSError, subprocess.SubprocessError):
        return []

    processes = []
    for line in result.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 3:
            continue
        pid, process_name, used_memory = parts
        label = _competition_label(process_name)
        if not label:
            continue
        try:
            processes.append(
                {
                    "pid": int(pid),
                    "name": Path(process_name).name,
                    "label": label,
                    "gpu_memory_mb": int(float(used_memory)),
                }
            )
        except ValueError:
            continue
    return processes


def _common_competition_processes() -> list[dict]:
    processes = []
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = proc.info.get("name") or ""
            cmdline = " ".join(proc.info.get("cmdline") or [])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        label = _competition_label(f"{name} {cmdline}")
        if label:
            processes.append({"pid": proc.info.get("pid"), "name": name, "label": label})
    return processes


def _competition_label(text: str) -> str | None:
    normalized = text.lower()
    for needle, label in COMPETITION_PROCESS_HINTS.items():
        if needle in normalized:
            return label
    return None


def main() -> None:
    import uvicorn

    uvicorn.run("app.server:app", host=WEB_HOST, port=WEB_PORT, reload=False)


if __name__ == "__main__":
    main()
