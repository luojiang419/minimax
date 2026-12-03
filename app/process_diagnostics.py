"""进程生命周期和底层故障记录；诊断失败不阻断生成服务。"""
from __future__ import annotations

import atexit
import faulthandler
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

_lock = threading.Lock()
_initialized = False
LOG_RETENTION_SECONDS = 24 * 60 * 60
LOG_CLEANUP_INTERVAL_SECONDS = 60 * 60
ACTIVE_SERVICE_LOGS = frozenset({"control-panel-service.log", "comfyui.log",
                                 "desktop-service-events.jsonl", "python-process-events.jsonl"})


def _legacy_fault_log_is_active(name: str, modified: float) -> bool:
    match = re.fullmatch(r"web-fault-(\d+)\.log", name)
    if not match:
        return False

    import psutil

    try:
        return psutil.Process(int(match[1])).create_time() <= modified
    except (psutil.NoSuchProcess, OverflowError):
        return False
    except psutil.AccessDenied:
        return True


def prune_old_logs(directory: Path, *, now: float | None = None) -> int:
    cutoff = (time.time() if now is None else now) - LOG_RETENTION_SECONDS
    try:
        paths = list(directory.iterdir())
    except OSError:
        return 0

    removed = 0
    for path in paths:
        name = path.name.lower()
        if name in ACTIVE_SERVICE_LOGS or path.suffix.lower() not in {".log", ".jsonl"}:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            modified = path.stat().st_mtime
            if modified > cutoff or _legacy_fault_log_is_active(name, modified):
                continue
            path.unlink()
            removed += 1
        except OSError:
            # 其他进程可能正在写入或刚清理完这个文件，下次按实际状态再检查。
            continue
    return removed


def _maintain_logs(directory: Path) -> None:
    while True:
        time.sleep(LOG_CLEANUP_INTERVAL_SECONDS)
        prune_old_logs(directory)


def failed_http_access(record) -> bool:
    # Uvicorn 的访问记录把 HTTP 状态码放在格式化参数的最后一项。
    status = record.args[-1] if isinstance(record.args, tuple) and record.args else None
    return not isinstance(status, int) or status >= 400


def record_event(root: Path, event: str, **details) -> None:
    try:
        directory = root / "logs"
        directory.mkdir(parents=True, exist_ok=True)
        record = {"time": datetime.now().astimezone().isoformat(), "observer_pid": os.getpid(),
                  "event": event, "details": details}
        data = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
        with _lock, (directory / "python-process-events.jsonl").open("ab", buffering=0) as stream:
            stream.write(data)
    except (OSError, ValueError, TypeError):
        # 磁盘满或日志目录不可写时，不能让诊断功能反过来终止服务。
        pass


def exit_details(code: int) -> dict:
    return {"exit_code": code, "exit_code_hex": f"0x{code & 0xffffffff:08X}", "success": code == 0}


def initialize_process_diagnostics(root: Path | None = None) -> None:
    global _initialized
    if _initialized:
        return
    _initialized = True
    root = root or Path(__file__).resolve().parents[1]
    started = time.monotonic()
    try:
        faulthandler.enable(all_threads=True)
    except (OSError, RuntimeError, ValueError):
        record_event(root, "fault_handler_unavailable", service="web")
    directory = root / "logs"
    prune_old_logs(directory)
    threading.Thread(target=_maintain_logs, args=(directory,), name="web-log-retention", daemon=True).start()
    record_event(root, "process_started", service="web", pid=os.getpid(), parent_pid=os.getppid())
    original = sys.excepthook

    def uncaught(kind, value, traceback):
        record_event(root, "uncaught_exception", service="web", exception_type=kind.__name__)
        original(kind, value, traceback)

    sys.excepthook = uncaught
    original_thread_hook = threading.excepthook

    def thread_uncaught(args):
        record_event(root, "uncaught_thread_exception", service="web", exception_type=args.exc_type.__name__)
        original_thread_hook(args)

    threading.excepthook = thread_uncaught
    atexit.register(lambda: record_event(root, "interpreter_exit", service="web", uptime_seconds=time.monotonic() - started))


def observe_child(process, root: Path, service: str) -> threading.Thread | None:
    # 没有真实 PID 的句柄不能被监视。
    if not isinstance(getattr(process, "pid", None), int):
        return None
    started = time.monotonic()
    record_event(root, "child_started", service=service, pid=process.pid)

    def wait():
        try:
            code = process.wait()
            record_event(root, "child_exit", service=service, pid=process.pid,
                         uptime_seconds=time.monotonic() - started, **exit_details(code))
        except (OSError, ValueError):
            record_event(root, "child_observation_failed", service=service, pid=process.pid)

    observer = threading.Thread(target=wait, name=f"{service}-exit-monitor", daemon=True)
    try:
        observer.start()
    except RuntimeError:
        record_event(root, "child_observation_failed", service=service, pid=process.pid)
        return None
    return observer
