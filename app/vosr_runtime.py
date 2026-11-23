"""VOSR 2.0 完整模型与现有魔塔运行时的按需补齐。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .clone_depth_runtime import FLAGS, check_canceled, download_verified, find_tool
from .process_lock import InterProcessLock

MODEL_FILES = {
    "args.json",
    "checkpoints/ema_model.safetensors",
    "Qwen-Image-vae-2d/config.json",
    "Qwen-Image-vae-2d/diffusion_pytorch_model.safetensors",
    "dinov2_vitl14_pretrain.pth",
}


def load_manifest(root: Path) -> dict:
    manifest = json.loads(
        (root / "scripts/vosr2-models.json").read_text(encoding="utf-8")
    )
    if manifest.get("schema") != 1 or manifest.get("model") != "VOSR2-1.4B-onestep":
        raise ValueError("VOSR 2.0 清单版本无效")
    if set(manifest.get("models", {})) != MODEL_FILES:
        raise ValueError("VOSR 2.0 清单必须包含完整配套模型")
    for spec in manifest["models"].values():
        if (
            not isinstance(spec.get("size"), int)
            or spec["size"] <= 0
            or not re.fullmatch(r"[a-f0-9]{64}", spec.get("sha256", ""))
            or not spec.get("urls")
            or any(
                not url.startswith("https://modelscope.cn/models/")
                for url in spec["urls"]
            )
        ):
            raise ValueError("VOSR 2.0 魔塔下载或校验配置无效")
    return manifest


def prepare_models(root: Path, emit=lambda *_: None, canceled=lambda: False) -> Path:
    root = Path(root)
    manifest = load_manifest(root)
    target = root / "models/clone/upscale/VOSR2"
    lock = InterProcessLock(root / "runtime/vosr2-models.lock", 1)
    while True:
        check_canceled(canceled)
        try:
            lock.__enter__()
            break
        except TimeoutError:
            emit(0, "等待其他任务补齐 VOSR 2.0 模型")
    try:
        assets = list(manifest["models"].items())
        total = sum(spec["size"] for _, spec in assets)
        done = 0
        for name, spec in assets:
            check_canceled(canceled)
            step = lambda percent, message, done=done, size=spec["size"]: emit(
                round((done + size * percent / 100) * 100 / total), message
            )
            download_verified(spec["urls"], target / name, spec, step, canceled)
            done += spec["size"]
        emit(100, "VOSR 2.0 完整配套模型已校验就绪")
        return target
    finally:
        lock.__exit__(None, None, None)


def worker_command(root: Path, emit=lambda *_: None) -> list[str]:
    """优先现有辅助 Python；缺依赖时复用已发布魔塔包，绝不覆盖宿主 torch。"""
    worker = root / "app/vosr_worker.py"
    command = [sys.executable, str(worker)]

    def probe(candidate):
        try:
            result = subprocess.run(
                candidate + ["--probe"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                timeout=120,
                creationflags=FLAGS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return False, str(error)
        return result.returncode == 0, result.stderr[-1200:]

    valid, detail = probe(command)
    if valid and find_tool(root, "ffmpeg") and find_tool(root, "ffprobe"):
        return command
    emit(0, "正在自动补齐 VOSR 2.0 推理依赖")
    if os.name != "nt" or sys.version_info[:2] != (3, 12):
        raise RuntimeError(
            "VOSR 2.0 需要可用的 CUDA 辅助 Python；当前平台无匹配的自动运行时："
            + detail
        )
    from .clone_depth_runtime import install_runtime, select_variant
    from .image_background_runtime import prepare_dependencies

    runtime_manifest = json.loads(
        (root / "scripts/clone-depth-runtime.json").read_text(encoding="utf-8")
    )
    variant = select_variant(runtime_manifest)
    with InterProcessLock(root / "runtime/clone-depth-install.lock", 1200):
        installed = install_runtime(
            root, runtime_manifest, variant, emit, lambda: False
        )
    extra = prepare_dependencies(root, emit)
    internal = installed / "runtime/video-depth-worker/_internal"
    command = [
        sys.executable,
        "-I",
        "-S",
        str(worker),
        "--dependency-path",
        str(extra),
        "--dependency-path",
        str(internal),
    ]
    valid, detail = probe(command)
    if not valid:
        raise RuntimeError("VOSR 2.0 魔塔依赖补齐后 CUDA 检查失败：" + detail)
    return command
