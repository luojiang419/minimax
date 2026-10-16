"""从公开魔塔依赖包恢复隔离后端，并验证真实节点注册和一条分块生成。"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.comfy_client import ComfyClient
from app.comfy_safety import install_input_safety
from app.h3_dependencies import backend_python_path, prepare_h3_dependencies
from app.h3_workflow import build_prompt, sanitize_request


def main():
    target = ROOT / ".tmp/h3-dependency-validation-0.4.125"
    output = ROOT / "outputs/h3-dependency-validation-0.4.125"
    if target.exists():
        raise FileExistsError("请使用新验证目录，避免复用已安装依赖")
    comfy = target / "vendor/ComfyUI"
    comfy.mkdir(parents=True)
    output.mkdir(parents=True, exist_ok=True)
    (target / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts/h3-dependencies.json", target / "scripts/h3-dependencies.json")
    (comfy / "main.py").write_text("# 模拟缺插件的旧本地后端\n", encoding="utf-8")
    (comfy / "comfyui_version.py").write_text('__version__ = "0.20.0"\n', encoding="utf-8")
    events = []

    def emit(percent, message):
        events.append({"percent": percent, "message": message})
        print(percent, message, flush=True)

    results = {"public_download": True, "events": events}
    # 模拟用户运行时缺少新增 Python 包，验证独立依赖覆盖目录。
    with patch("app.h3_dependencies.metadata.version", return_value="old"):
        assert prepare_h3_dependencies(target, comfy, emit)
    with patch("app.h3_dependencies.download_verified", side_effect=AssertionError("完整依赖不得再次联网")):
        assert not prepare_h3_dependencies(target, comfy, emit)
    results["second_start_offline"] = True
    (target / "comfy_extensions").mkdir()
    shutil.copy2(ROOT / "comfy_extensions/input_safety.py", target / "comfy_extensions/input_safety.py")
    # 输入限制工具从本项目读取 helper，目标仅为隔离后端。
    install_input_safety(comfy)
    models = {"base_path": str(ROOT / "vendor/ComfyUI"), "is_default": True}
    for name in ("diffusion_models", "text_encoders", "vae", "loras", "controlnet"):
        models[name] = "models/" + name + "/"
    config = target / "model-paths.yaml"
    config.write_text(yaml.safe_dump({"validation": models}), encoding="utf-8")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "PYTHONPATH": str(backend_python_path(target)), "PYTHONUTF8": "1"}
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(key, None)
    command = [sys.executable, str(comfy / "main.py"), "--listen", "127.0.0.1", "--port", str(port),
               "--lowvram", "--disable-auto-launch", "--reserve-vram", "2", "--vram-headroom", "2",
               "--database-url", "sqlite:///:memory:", "--extra-model-paths-config", str(config),
               "--output-directory", str(output)]
    backend = None
    try:
        with (output / "comfy.log").open("wb") as log:
            backend = subprocess.Popen(command, cwd=comfy, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + 120
        client = ComfyClient()
        client.base_url = base
        while time.monotonic() < deadline:
            if backend.poll() is not None:
                raise RuntimeError("隔离 ComfyUI 启动失败，见 comfy.log")
            try:
                info = client._get_json("/object_info", timeout=2)
                break
            except (OSError, TimeoutError):
                time.sleep(1)
        else:
            raise TimeoutError("隔离后端启动超时")
        required = ("H3MemoryOptimization", "H3AIMDOResidencyLimiter", "MiniMaxCloneDepthControlApply")
        results["nodes"] = {name: name in info for name in required}
        assert all(results["nodes"].values()), results["nodes"]
        print("公开依赖包恢复后，三个节点均已注册", flush=True)
        client.ensure_running = lambda: None
        req = sanitize_request({"prompt": "A paper boat floats gently on calm blue water, soft daylight.",
                                "resolution": "0.2MP 16:9 - 608x352", "duration": 1, "steps": 4,
                                "seed": 42, "memory_chunk_rows": 2048})
        # sanitize_request 不接受外部直接指定分块；使用内部请求字段。
        from dataclasses import replace
        req = replace(req, memory_chunk_rows=2048)
        graph = build_prompt(req, acceleration_mode="standard", nsfw_enabled=False)
        client._copy_latest_video = lambda prompt_id, started: next(output.rglob("*.mp4"))
        video = client.run_prompt(graph, timeout_seconds=1200, on_progress=lambda _, message: print(message, flush=True))
        results["video"] = str(video)
        results["video_bytes"] = video.stat().st_size
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,nb_frames", "-of", "json", str(video)],
                               capture_output=True, text=True, check=True)
        results["ffprobe"] = json.loads(probe.stdout)
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-f", "null", "-"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        results["full_decode"] = True
    finally:
        if backend:
            backend.terminate()
            try:
                backend.wait(timeout=15)
            except subprocess.TimeoutExpired:
                backend.kill()
                backend.wait(timeout=10)
        (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    # 同版本缺节点场景：保持 ComfyUI 与 Python 不变，只移走两组插件。
    # 验证已校验的下载缓存可离线补齐，且不会重新安装兼容后端。
    for name in ("H3-Optimizations", "minimax_clone_depth_control"):
        source = (comfy / "custom_nodes" / name).resolve()
        destination = (target / ("removed-" + name)).resolve()
        assert source.is_relative_to(target.resolve()) and destination.is_relative_to(target.resolve())
        source.rename(destination)
    from app.h3_dependencies import download_verified
    with patch("app.h3_dependencies.download_verified", wraps=download_verified) as download, \
            patch("urllib.request.urlopen", side_effect=AssertionError("已验证缓存不应再次联网")):
        assert prepare_h3_dependencies(target, comfy, emit)
        assert download.call_count == 1
        assert download.call_args.args[2] == json.loads((target / "scripts/h3-dependencies.json").read_text())["nodes"]
    results["same_version_missing_plugins_repaired_offline"] = True
    (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("验证完成：", output / "results.json", flush=True)


if __name__ == "__main__":
    main()
