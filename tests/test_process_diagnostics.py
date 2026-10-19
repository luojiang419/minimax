"""通过真实隔离进程验证退出和 native crash；不操作用户服务。"""
import json
import os
import subprocess
import sys
from pathlib import Path

from app.process_diagnostics import exit_details, observe_child, record_event

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def events(root):
    return [json.loads(line) for line in (root / "logs/python-process-events.jsonl").read_text(encoding="utf-8").splitlines()]


def run_isolated(root, code):
    setup = "from pathlib import Path; from app.process_diagnostics import initialize_process_diagnostics; "
    setup += f"initialize_process_diagnostics(Path({str(root)!r})); "
    return subprocess.run([sys.executable, "-u", "-c", setup + code], cwd=ROOT,
                          capture_output=True, timeout=20, creationflags=NO_WINDOW, check=False)


def test_normal_exit_and_uncaught_exception_are_distinct(tmp_path):
    normal = tmp_path / "normal"
    assert run_isolated(normal, "pass").returncode == 0
    assert [item["event"] for item in events(normal)] == ["process_started", "interpreter_exit"]
    failed = tmp_path / "failed"
    result = run_isolated(failed, "raise RuntimeError('isolated failure')")
    assert result.returncode == 1
    assert b"isolated failure" in result.stderr
    assert [item["event"] for item in events(failed)] == ["process_started", "uncaught_exception", "interpreter_exit"]
    assert events(failed)[1]["details"]["exception_type"] == "RuntimeError"


def test_native_abort_leaves_stack_without_python_exit(tmp_path):
    result = run_isolated(tmp_path, "import os; os.abort()")
    assert result.returncode != 0
    log = next((tmp_path / "logs").glob("web-fault-*.log")).read_text(encoding="utf-8")
    assert "Fatal Python error" in log
    assert '<string>' in log
    assert [item["event"] for item in events(tmp_path)] == ["process_started"]


def test_worker_thread_exception_is_recorded(tmp_path):
    result = run_isolated(tmp_path, "import threading; t=threading.Thread(target=lambda: 1/0); t.start(); t.join()")
    assert result.returncode == 0
    assert [item["event"] for item in events(tmp_path)] == ["process_started", "uncaught_thread_exception", "interpreter_exit"]
    assert events(tmp_path)[1]["details"]["exception_type"] == "ZeroDivisionError"


def test_child_observer_preserves_exit_code(tmp_path):
    child = subprocess.Popen([sys.executable, "-c", "raise SystemExit(7)"], creationflags=NO_WINDOW)
    observer = observe_child(child, tmp_path, "comfyui")
    observer.join(timeout=10)
    assert not observer.is_alive()
    assert [item["event"] for item in events(tmp_path)] == ["child_started", "child_exit"]
    assert events(tmp_path)[1]["details"]["exit_code"] == 7
    assert events(tmp_path)[1]["details"]["exit_code_hex"] == "0x00000007"


def test_fault_status_and_unwritable_log_do_not_break_service(tmp_path):
    assert exit_details(-1073741819)["exit_code_hex"] == "0xC0000005"
    blocked = tmp_path / "file"
    blocked.write_text("not a directory")
    record_event(blocked, "test")
    assert run_isolated(blocked, "pass").returncode == 0


def test_comfy_launcher_enables_native_fault_stack():
    from app.comfy_client import _build_comfy_command
    command = _build_comfy_command()
    assert command[1:4] == ["-u", "-X", "faulthandler"]
