"""进程生命周期和底层故障记录；诊断失败不阻断生成服务。"""
from __future__ import annotations

import atexit
import faulthandler
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

_lock = threading.Lock()
_fault_file = None
_initialized = False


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
    global _fault_file, _initialized
    if _initialized:
        return
    _initialized = True
    root = root or Path(__file__).resolve().parents[1]
    started = time.monotonic()
    try:
        directory = root / "logs"
        directory.mkdir(parents=True, exist_ok=True)
        _fault_file = (directory / f"web-fault-{os.getpid()}.log").open("a", encoding="utf-8")
        _fault_file.write(f"\nWeb process pid={os.getpid()} started={datetime.now().astimezone().isoformat()}\n")
        _fault_file.flush()
        faulthandler.enable(file=_fault_file, all_threads=True)
    except (OSError, RuntimeError, ValueError):
        record_event(root, "fault_handler_unavailable", service="web")
    record_event(root, "process_started", service="web", pid=os.getpid(), parent_pid=os.getppid(),
                 fault_log=f"web-fault-{os.getpid()}.log")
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
