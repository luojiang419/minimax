"""图片和视频保留模型，另一类任务到来时在 GPU 锁边界交接。"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import psutil

from .process_lock import InterProcessLock
from .local_assistant_residency import release_for_generation as release_assistant


def _ticket(directory: Path, job_id: str, kind="video") -> Path:
    key = hashlib.sha256(job_id.encode()).hexdigest()
    return directory / f"runtime/{kind}-priority" / f"{os.getpid()}-{key}.json"


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def reserve_video(directory: Path, job_id: str) -> None:
    release_assistant(directory)
    _write(_ticket(directory, job_id), {
        "pid": os.getpid(), "created": psutil.Process().create_time(),
    })


def finish_video(directory: Path, job_id: str) -> None:
    _ticket(directory, job_id).unlink(missing_ok=True)


def videos_pending(directory: Path) -> bool:
    return _pending(directory, "video")


def _pending(directory: Path, kind: str) -> bool:
    pending = False
    for path in (directory / f"runtime/{kind}-priority").glob("*.json"):
        try:
            ticket = json.loads(path.read_text(encoding="utf-8"))
            alive = psutil.Process(ticket["pid"]).create_time() == ticket["created"]
        except (psutil.NoSuchProcess, ValueError, KeyError, TypeError):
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
def image_gpu_slot(directory: Path, waiting=lambda: None, timeout=6 * 3600, check=lambda: None):
    ticket = _ticket(directory, uuid.uuid4().hex, "image")
    _write(ticket, {"pid": os.getpid(), "created": psutil.Process().create_time()})
    try:
        with _gpu_slot(directory, "image", waiting, timeout, check):
            yield
    finally:
        ticket.unlink(missing_ok=True)


def video_gpu_slot(directory: Path, waiting=lambda: None, timeout=6 * 3600, check=lambda: None):
    return _gpu_slot(directory, "video", waiting, timeout, check)


def _should_yield(directory: Path, kind: str) -> bool:
    video_resident = (directory / "runtime/video-model-resident.json").exists()
    if kind == "video":
        return video_resident and _pending(directory, "image")
    # 图片驻留或尚无驻留模型时仍优先视频；视频驻留时让已就绪的图片先切换。
    return not video_resident and videos_pending(directory)


@contextmanager
def _gpu_slot(directory: Path, kind: str, waiting, timeout, check=lambda: None):
    release_assistant(directory)
    def check_handoff():
        check()
        release_assistant(directory)

    deadline = time.monotonic() + timeout
    notified = False
    while True:
        check()
        if time.monotonic() >= deadline:
            raise TimeoutError("等待其他生成任务释放 GPU 超时")
        if _should_yield(directory, kind):
            if not notified:
                waiting()
                notified = True
            time.sleep(0.1)
            continue
        with InterProcessLock(directory / "runtime/clone-gpu.lock", max(0, deadline - time.monotonic()), check_handoff):
            check()
            # 等锁期间可能收到另一类任务，必须在锁内重新检查交接。
            if not _should_yield(directory, kind):
                release_assistant(directory)
                yield
                return


def mark_image_models(directory: Path) -> None:
    # 仅在持有 GPU 锁时读写。提前登记，图片执行失败也需要先清理再进入视频。
    _write(directory / "runtime/image-model-resident.json", {"loaded_at": time.time()})
    (directory / "runtime/video-model-resident.json").unlink(missing_ok=True)


def mark_video_models(directory: Path) -> None:
    _write(directory / "runtime/video-model-resident.json", {"loaded_at": time.time()})
    (directory / "runtime/image-model-resident.json").unlink(missing_ok=True)


def release_image_models(directory: Path, comfy) -> bool:
    # 独立图片后端的缓存不在主 ComfyUI 进程里；旧标记还可能在重启后丢失。
    # 调用方已持有 GPU 锁，先清理已登记且归属确认的图片后端，再交接主后端。
    endpoint = getattr(comfy, "base_url", None)
    local = isinstance(endpoint, str) and urlsplit(endpoint).hostname in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
    released = _release_standalone_image_models(directory) if local else False
    return _release_models(directory, comfy, "image") or released


def _release_standalone_image_models(directory: Path) -> bool:
    from .config import COMFY_HOST
    from .comfy_client import ComfyClient

    if COMFY_HOST not in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
        return False
    directory = Path(directory)
    root = directory.parent.resolve()
    released = False
    for backend, module, settings_file in (
        ("workflow-backend", "app.workflow_runtime", "workflow-extensions.json"),
        ("moss-backend", "app.moss_runtime", "moss-runtime.json"),
    ):
        try:
            saved = json.loads((directory / f"runtime/{backend}/process.json").read_text(encoding="utf-8"))
            process = psutil.Process(saved["pid"])
            command = process.cmdline()
            if (process.create_time() != saved["created"] or module not in command
                    or "--root" not in command
                    or Path(command[command.index("--root") + 1]).resolve() != root):
                continue
            port = saved.get("port")
            if port is None:
                port = json.loads((root / "config" / settings_file).read_text(encoding="utf-8"))["port"]
            if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
                continue
            if not any(row.pid == process.pid and row.status == psutil.CONN_LISTEN
                       and row.laddr.port == port for row in psutil.net_connections(kind="tcp")):
                continue
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, ValueError, KeyError, TypeError, IndexError):
            # 不启动已停止的后端，也不操作PID复用、其他项目或无归属的服务。
            continue
        client = ComfyClient()
        client.base_url = f"http://127.0.0.1:{port}"
        try:
            # 方法会先确认队列空闲，再等待两次清理图完成；失败时禁止开始视频。
            client.release_models_for_switch()
            released = True
        finally:
            client._startup_executor.shutdown(wait=False)
    return released


def release_video_models(directory: Path, comfy) -> bool:
    return _release_models(directory, comfy, "video")


def release_local_models_for_auxiliary(directory: Path, comfy) -> bool:
    """调用方持有 GPU 锁；辅助推理前同步释放本机生成模型，不启动后端。"""
    from .config import COMFY_HOST

    if COMFY_HOST not in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
        return False
    status = comfy.probe()
    if not status["ready"]:
        if status.get("state") == "offline":
            return False
        raise RuntimeError("无法确认本地生成后端空闲，暂不启动辅助推理：" + status.get("message", "后端未就绪"))
    # 旧版本或其他进程的模型缓存可能没有驻留标记，仍须确认释放完成。
    comfy.release_models_for_switch()
    for kind in ("image", "video"):
        (directory / f"runtime/{kind}-model-resident.json").unlink(missing_ok=True)
    return True


def _release_models(directory: Path, comfy, kind: str) -> bool:
    """调用方持有 GPU 锁；清理图 history 成功后才允许进入视频。"""
    marker = directory / f"runtime/{kind}-model-resident.json"
    if not marker.exists():
        return False
    comfy.ensure_running()
    comfy.release_models_for_switch()
    marker.unlink(missing_ok=True)
    return True
