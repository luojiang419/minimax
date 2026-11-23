"""Test an installed copy on separate ports without touching existing services."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

import psutil


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("install_root", type=Path)
    args = parser.parse_args()
    root = args.install_root.resolve()
    for port in (17860, 18188):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH", "MINIMAX_ROOT", "CUDA_PATH", "CUDA_HOME"):
        env.pop(key, None)
    env.update(MINIMAX_WEB_PORT="17860", MINIMAX_COMFY_PORT="18188", PYTHONNOUSERSITE="1")
    env["PATH"] = str(root / "runtime/ffmpeg") + os.pathsep + os.environ["SystemRoot"] + "\\System32"
    log_path = root / "logs/installer-verification.log"
    log_path.parent.mkdir(exist_ok=True)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(url: str, data: bytes | None = None):
        request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        with client.open(request, timeout=5) as response:
            return json.load(response)

    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen([str(root / "runtime/python/python.exe"), "-s", "-m", "app.server"],
                                   cwd=root, env=env, stdout=log, stderr=log,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 60
            while True:
                try:
                    config = get("http://127.0.0.1:17860/api/config")
                    break
                except Exception:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError(f"Web service did not start; see {log_path}")
                    time.sleep(1)
            print("WEB_API_OK", flush=True)
            print(json.dumps(get("http://127.0.0.1:17860/api/comfy/start", b"{}")), flush=True)
            deadline = time.monotonic() + 180
            while True:
                status = get("http://127.0.0.1:17860/api/status")
                if status.get("ready") and status.get("h3_nodes", {}).get("ok"):
                    break
                if status.get("backend_start", {}).get("state") == "error" or time.monotonic() > deadline:
                    raise RuntimeError(json.dumps(status, ensure_ascii=False))
                time.sleep(2)
            nodes = get("http://127.0.0.1:18188/object_info")
            required = ["MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo", "MiniMaxUnboundedBasicScheduler"]
            assert all(name in nodes for name in required), required
            report = {"web_api": "passed", "comfy_backend": status, "required_nodes": required,
                      "system": get("http://127.0.0.1:18188/system_stats"),
                      "models": {str(p.relative_to(root)): p.stat().st_size for p in
                                 (root / "vendor/ComfyUI/models").rglob("*.safetensors")}}
            report_path = root / "logs/installer-verification.json"
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"COMFY_BACKEND_OK {report_path}", flush=True)
        finally:
            try:
                descendants = psutil.Process(process.pid).children(recursive=True)
            except psutil.NoSuchProcess:
                descendants = []
            for child in reversed(descendants):
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=20)
            _, remaining = psutil.wait_procs(descendants, timeout=20)
            for child in remaining:
                child.kill()


if __name__ == "__main__":
    main()
