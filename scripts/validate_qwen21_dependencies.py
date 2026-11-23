"""从公开魔塔资源恢复空后端，验证同版本补丁、离线复用和真实节点注册。"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.h3_dependencies import backend_python_path, prepare_h3_dependencies


def validate(target: Path):
    if target.exists():
        raise FileExistsError("恢复验收必须使用全新目录")
    scripts = target / "scripts"
    scripts.mkdir(parents=True)
    for name in ("h3-dependencies.json", "qwen21-dependencies.json"):
        (scripts / name).write_bytes((ROOT / "scripts" / name).read_bytes())
    feature = "scripts/qwen21-dependencies.json"
    manifest = json.loads((target / feature).read_text(encoding="utf-8"))
    comfy = target / "vendor/ComfyUI"
    comfy.mkdir(parents=True)
    (comfy / "main.py").write_text("# same-version old backend\n")
    (comfy / "comfyui_version.py").write_text('__version__ = "0.33.4"\n')
    model = comfy / "models/user-preserved.safetensors"
    model.parent.mkdir()
    model.write_bytes(b"keep user models")
    results = {}
    def emit(percent, message):
        print(percent, message, flush=True)
    assert prepare_h3_dependencies(target, comfy, emit, manifest_name=feature)
    results["anonymous_download_and_same_version_install"] = True
    with patch("urllib.request.urlopen", side_effect=AssertionError("完整资源不得联网")):
        assert not prepare_h3_dependencies(target, comfy, manifest_name=feature)
        (comfy / "comfy/ldm/qwen_image21/model.py").write_text("damaged")
        assert prepare_h3_dependencies(target, comfy, manifest_name=feature)
        assert not prepare_h3_dependencies(target, comfy, manifest_name=feature)
        # 没有激活图片功能时，视频使用的原稳定清单同样无需联网。
        assert not prepare_h3_dependencies(target, comfy)
    results.update(second_start_offline=True, corrupt_same_version_repaired_from_cache=True,
                   stable_h3_snapshot_remains_usable=True, user_models_preserved=model.read_bytes() == b"keep user models")
    models = {"h3": {"base_path": str(ROOT / "vendor/ComfyUI"), **{
        name: "models/" + name for name in ("diffusion_models", "text_encoders", "vae", "loras", "controlnet")
    }}}
    config = target / "model-paths.json"
    config.write_text(json.dumps(models), encoding="utf-8")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "PYTHONPATH": str(backend_python_path(target, manifest)), "PYTHONUTF8": "1"}
    process = None
    try:
        with (target / "node-registration.log").open("wb") as log:
            process = subprocess.Popen([sys.executable, str(comfy / "main.py"), "--cpu", "--listen", "127.0.0.1",
                "--port", str(port), "--extra-model-paths-config", str(config), "--disable-auto-launch", "--disable-api-nodes"],
                cwd=comfy, env=env, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("恢复后的真实后端未启动，见 node-registration.log")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/object_info", timeout=3) as response:
                    info = json.load(response)
                break
            except OSError:
                time.sleep(1)
        else:
            raise TimeoutError("节点注册超时")
        required = ["UnetLoaderGGUF", "TextEncodeQwenImage21", "QwenImage21Cache", "MiniMaxH3ImageToVideo",
                    "MiniMaxH3ReferenceToVideo", "H3MemoryOptimization", "MiniMaxCloneDepthControlApply"]
        results["nodes"] = {name: name in info for name in required}
        assert all(results["nodes"].values()), results
        results["comfy_version"] = "0.33.4"
    finally:
        if process:
            import psutil
            p = psutil.Process(process.pid)
            children = p.children(recursive=True)
            for child in children:
                child.terminate()
            p.terminate()
            _, alive = psutil.wait_procs([p, *children], timeout=10)
            for item in alive:
                item.kill()
        (target / "verification.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=Path, required=True)
    args = parser.parse_args()
    validate(args.target.resolve())
