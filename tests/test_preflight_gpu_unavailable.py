"""资源探测无 stdout 时仍返回可操作的预检结果，不能阻断图片转视频。"""
import subprocess
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.server import _gpu_resources, app


def test_preflight_does_not_crash_when_gpu_process_query_returns_no_stdout():
    with patch("app.server.shutil.which", return_value="nvidia-smi"), \
            patch("app.server.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=None)), \
            patch("app.server._common_competition_processes", return_value=[]):
        response = TestClient(app).get("/api/preflight")
    assert response.status_code == 200
    data = response.json()
    assert any(r["kind"] == "gpu_unknown" for r in data["reasons"])
    assert "continue" in data["actions"]


def test_windows_gpu_output_with_non_utf8_diagnostics_still_reports_valid_gpu():
    original_run = subprocess.run
    def gpu_output(command, **kwargs):
        return original_run([sys.executable, "-c",
            "import sys;sys.stdout.buffer.write(b'Test GPU, 0, 100, 16000, 40\\n\\xb9\\xfa\\n')"], **kwargs)
    with patch("app.server.shutil.which", return_value="nvidia-smi"), \
            patch("app.server.subprocess.run", side_effect=gpu_output):
        devices = _gpu_resources()
    assert devices[0]["name"] == "Test GPU"
