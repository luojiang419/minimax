"""图片保留缓存，视频排队时在共享 GPU 锁边界优先交接。"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import psutil

from .process_lock import InterProcessLock


def _ticket(directory: Path, job_id: str) -> Path:
    key = hashlib.sha256(job_id.encode()).hexdigest()
    return directory / "runtime/video-priority" / f"{os.getpid()}-{key}.json"


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def reserve_video(directory: Path, job_id: str) -> None:
    _write(_ticket(directory, job_id), {
        "pid": os.getpid(), "created": psutil.Process().create_time(),
    })


def finish_video(directory: Path, job_id: str) -> None:
    _ticket(directory, job_id).unlink(missing_ok=True)


def videos_pending(directory: Path) -> bool:
    pending = False
    for path in (directory / "runtime/video-priority").glob("*.json"):
        try:
            ticket = json.loads(path.read_text(encoding="utf-8"))
            alive = psutil.Process(ticket["pid"]).create_time() == ticket["created"]
        except (psutil.NoSuchProcess, ValueError, KeyError):
            alive = False
        except psutil.AccessDenied:
            alive = True
        except FileNotFoundError:
            continue
        if alive:
            pending = True
        else:
            path.unlink(missing_ok=True)
    return pending


@contextmanager
def image_gpu_slot(directory: Path, waiting=lambda: None, timeout=6 * 3600):
    deadline = time.monotonic() + timeout
    notified = False
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError("等待视频队列释放 GPU 超时")
        if videos_pending(directory):
            if not notified:
                waiting()
                notified = True
            time.sleep(0.1)
            continue
        with InterProcessLock(directory / "runtime/clone-gpu.lock", max(0, deadline - time.monotonic())):
            # 等锁期间可能收到了视频，重新检查后让视频先取得 GPU。
            if not videos_pending(directory):
                yield
                return


def mark_image_models(directory: Path) -> None:
    # 仅在持有 GPU 锁时读写。提前登记，图片执行失败也需要先清理再进入视频。
    _write(directory / "runtime/image-model-resident.json", {"loaded_at": time.time()})


def release_image_models(directory: Path, comfy) -> bool:
    """调用方持有 GPU 锁；清理图 history 成功后才允许进入视频。"""
    marker = directory / "runtime/image-model-resident.json"
    if not marker.exists():
        return False
    comfy.ensure_running()
    comfy.release_image_cache_for_video()
    marker.unlink(missing_ok=True)
    return True
