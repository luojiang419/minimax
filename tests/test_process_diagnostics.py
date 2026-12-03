"""通过真实隔离进程验证退出和 native crash；不操作用户服务。"""
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from app.process_diagnostics import LOG_RETENTION_SECONDS, exit_details, failed_http_access, observe_child, prune_old_logs, record_event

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
    assert not list((normal / "logs").glob("web-fault-*.log"))
    failed = tmp_path / "failed"
    result = run_isolated(failed, "raise RuntimeError('isolated failure')")
    assert result.returncode == 1
    assert b"isolated failure" in result.stderr
    assert [item["event"] for item in events(failed)] == ["process_started", "uncaught_exception", "interpreter_exit"]
    assert events(failed)[1]["details"]["exception_type"] == "RuntimeError"


def test_native_abort_leaves_stack_without_python_exit(tmp_path):
    result = run_isolated(tmp_path, "import os; os.abort()")
    assert result.returncode != 0
    assert b"Fatal Python error" in result.stderr
    assert b'<string>' in result.stderr
    assert not list((tmp_path / "logs").glob("web-fault-*.log"))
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


def test_log_retention_respects_age_files_and_active_services(tmp_path):
    current_time = time.time()
    future = current_time + 2 * LOG_RETENTION_SECONDS
    live_fault = f"web-fault-{os.getpid()}.log"
    old_files = ["web-fault-2147483647.log", "test-service.err.log", "archived-events.jsonl"]
    protected = ["control-panel-service.log", "comfyui.log", "desktop-service-events.jsonl",
                 "python-process-events.jsonl", live_fault, "cleanup-plan.json", "cleanup-project.ps1"]
    for name in (*old_files, *protected):
        path = tmp_path / name
        path.write_text("test data")
        os.utime(path, (current_time, current_time))
    recent = tmp_path / "recent.log"
    recent.write_text("recent data")
    os.utime(recent, (future - 3600, future - 3600))
    (tmp_path / "folder.log").mkdir()

    assert prune_old_logs(tmp_path, now=future) == len(old_files)
    assert {path.name for path in tmp_path.iterdir()} == {*protected, "recent.log", "folder.log"}


def test_cleanup_runs_at_startup_and_repeats_without_new_requests(tmp_path):
    import textwrap

    directory = tmp_path / "logs"
    directory.mkdir()
    expired = time.time() - LOG_RETENTION_SECONDS - 60
    startup_log = directory / "old-at-startup.log"
    startup_log.write_text("expired")
    os.utime(startup_log, (expired, expired))
    code = textwrap.dedent(f"""\
        import os, time
        from pathlib import Path
        from app import process_diagnostics as diagnostics
        diagnostics.LOG_CLEANUP_INTERVAL_SECONDS = 0.05
        diagnostics.initialize_process_diagnostics(Path({str(tmp_path)!r}))
        assert not Path({str(startup_log)!r}).exists()
        delayed = Path({str(directory / 'old-during-run.log')!r})
        delayed.write_text('expired')
        os.utime(delayed, ({expired!r}, {expired!r}))
        deadline = time.monotonic() + 3
        while delayed.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not delayed.exists()
    """)
    result = subprocess.run([sys.executable, "-u", "-c", code], cwd=ROOT, capture_output=True, timeout=10,
                            creationflags=NO_WINDOW, check=False)
    assert result.returncode == 0, result.stderr


def test_only_http_failure_access_is_logged():
    for status in (200, 204, 302, 304, 400, 404, 503):
        event = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 0, '%s - "%s %s HTTP/%s" %d',
                                  ("127.0.0.1:1234", "GET", "/api/status", "1.1", status), None)
        assert failed_http_access(event) == (status >= 400)


def test_comfy_launcher_enables_native_fault_stack():
    from app.comfy_client import _build_comfy_command
    command = _build_comfy_command()
    assert command[1:4] == ["-u", "-X", "faulthandler"]
