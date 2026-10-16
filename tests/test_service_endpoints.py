"""真实 socket 与真实 API 启动验收；不占用固定端口、不调用 GPU。"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from app.service_endpoints import bind_available, owned_listener, select_comfy_port

ROOT = Path(__file__).resolve().parents[1]


def test_conflicting_listener_is_preserved_and_new_socket_is_reserved():
    with bind_available("0.0.0.0", 0) as foreign:
        preferred = foreign.getsockname()[1]
        with bind_available("0.0.0.0", preferred) as selected:
            assert selected.getsockname()[1] != preferred
            with socket.create_connection(("127.0.0.1", preferred), timeout=1):
                pass
            with socket.socket() as another:
                try:
                    another.bind(("0.0.0.0", selected.getsockname()[1]))
                except OSError:
                    pass
                else:
                    raise AssertionError("选出的端口必须保持占用直到服务器接管")


def test_comfy_skips_foreign_listener_and_leaves_remote_port_unchanged():
    with bind_available("0.0.0.0", 0) as foreign:
        port = foreign.getsockname()[1]
        assert not owned_listener(ROOT, port, "comfy")
        assert select_comfy_port(ROOT, "127.0.0.1", port) != port
        assert select_comfy_port(ROOT, "192.0.2.1", port) == port


def test_real_web_starts_with_both_preferred_ports_occupied(tmp_path):
    with bind_available("0.0.0.0", 0) as web, bind_available("0.0.0.0", 0) as comfy:
        web_port, comfy_port = web.getsockname()[1], comfy.getsockname()[1]
        endpoint_path = tmp_path / "endpoints.json"
        env = {**os.environ, "MINIMAX_WEB_HOST": "0.0.0.0", "MINIMAX_WEB_PORT": str(web_port),
               "MINIMAX_COMFY_PORT": str(comfy_port), "MINIMAX_SERVICE_ENDPOINTS_FILE": str(endpoint_path),
               "MINIMAX_JOB_DATABASE_FILE": str(tmp_path / "jobs.sqlite3")}
        log_path = tmp_path / "server.log"
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen([sys.executable, "-m", "app.server"], cwd=ROOT, env=env,
                                       stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            try:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    assert process.poll() is None, log_path.read_text(encoding="utf-8")
                    if endpoint_path.exists():
                        endpoints = json.loads(endpoint_path.read_text(encoding="utf-8"))
                        try:
                            with urllib.request.urlopen(f"http://127.0.0.1:{endpoints['web_port']}/api/node-info", timeout=1) as response:
                                assert json.load(response)["api"] == "minimax-compute-node"
                            break
                        except OSError:
                            pass
                    time.sleep(0.1)
                else:
                    raise AssertionError(log_path.read_text(encoding="utf-8"))
                assert endpoints["web_port"] != web_port
                assert endpoints["comfy_port"] != comfy_port
                assert endpoints["web_port"] != endpoints["comfy_port"]
                for port in [web_port, comfy_port]:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        pass
                for path in ["/api/config", "/clone-center/index.html", "/generation-eta.js"]:
                    with urllib.request.urlopen(f"http://127.0.0.1:{endpoints['web_port']}{path}", timeout=5) as response:
                        assert response.status == 200
            finally:
                process.terminate()
                process.wait(timeout=10)
