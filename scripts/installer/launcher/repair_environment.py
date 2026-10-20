"""由原生维护器提取并使用目标便携 Python 执行；不依赖系统 Python。"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path


def emit(percent, message):
    print(f"[{percent}%] {message}", flush=True)


def probe(root: Path):
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("需要工作台配套的 Python 3.12")
    for name in ("fastapi", "uvicorn", "numpy", "PIL", "cv2", "safetensors",
                 "torch", "torchvision", "torchaudio", "transformers", "sentencepiece",
                 "triton", "sageattention", "aiohttp", "requests", "einops"):
        importlib.import_module(name)
    for tool in ("ffmpeg", "ffprobe"):
        subprocess.run([str(root / "runtime/ffmpeg" / f"{tool}.exe"), "-version"],
                       capture_output=True, check=True, timeout=30)
    if not (root / "vendor/ComfyUI/main.py").is_file():
        raise RuntimeError("ComfyUI 基础文件缺失")
    for name in ("sd.py", "model_management.py", "model_patcher.py", "utils.py", "latent_formats.py", "ops.py"):
        if not (root / "vendor/ComfyUI/comfy" / name).is_file():
            raise RuntimeError(f"ComfyUI 基础模块缺失：{name}")
    emit(100, "Python、推理模块和媒体工具检查通过")


def dependencies(root: Path, features: set[str], repair: bool):
    from app.h3_dependencies import (
        _valid_tree,
        backend_python_path,
        prepare_h3_dependencies,
    )
    # 图片兼容快照同时覆盖 H3 基础节点；复用项目完整快照补齐机制。
    name = "scripts/qwen21-dependencies.json"
    manifest = json.loads((root / name).read_text(encoding="utf-8"))
    comfy = root / "vendor/ComfyUI"
    if repair:
        prepare_h3_dependencies(root, comfy, emit, manifest_name=name)
    if not _valid_tree(comfy, manifest["nodes"]):
        raise RuntimeError("生成节点缺失或损坏")
    if not _valid_tree(comfy, manifest["backend"], "comfy/"):
        raise RuntimeError("ComfyUI 兼容后端缺失或损坏")
    overlay = root / "outputs/runtime/h3-python" / manifest["version"]
    if not _valid_tree(overlay, manifest["backend"], "python/"):
        # 兼容完整运行时原生安装的相同依赖；进一步真实导入，不能只相信 ready 标记。
        from importlib import metadata
        for package, version in manifest["packages"].items():
            if metadata.version(package) != version:
                raise RuntimeError(f"后端依赖不匹配：{package}")
    else:
        sys.path.insert(0, str(overlay))
    if repair:
        (root / "outputs/runtime/qwen-compat-active.json").write_text(
            json.dumps({"version": manifest["version"]}), encoding="utf-8")
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("未发现可用 NVIDIA CUDA 设备；请安装兼容显卡驱动，或选择纯云端模式")
    test = torch.ones(16, device="cuda")
    if test.sum().item() != 16:
        raise RuntimeError("GPU 运算检查失败")
    for name in ("comfy_kitchen", "comfy_aimdo", "safetensors", "sageattention"):
        importlib.import_module(name)
    sys.path.insert(0, str(comfy))
    importlib.import_module("comfy.model_management")
    importlib.import_module("nodes")
    emit(100, f"后端依赖及 GPU 运算通过：{torch.cuda.get_device_name(0)}")
    if "clone" in features:
        if repair:
            from app.clone_aux_runtime import prepare_auxiliary
            from app.clone_depth_runtime import prepare_depth
            prepare_depth(root, emit=emit)
            prepare_auxiliary(root, upscale=True, emit=emit)
        else:
            from app.clone_depth_runtime import matches
            models = json.loads((root / "scripts/clone-models.json").read_text(encoding="utf-8"))
            for key in ("depth/video-depth-anything-small/video_depth_anything_vits.pth", "upscale/RealESRGAN_x2plus.pth"):
                if not matches(root / "models/clone" / key, models["models"][key]):
                    raise RuntimeError(f"辅助模型缺失或损坏：{key}")
    if "background" in features:
        if repair:
            from app.image_background_runtime import prepare_dependencies, prepare_model
            prepare_dependencies(root, emit)
            prepare_model(root, emit)
        else:
            from app.clone_depth_runtime import matches
            from app.image_background_runtime import (
                load_dependency_manifest,
                load_model_manifest,
            )
            spec = load_model_manifest(root)
            for filename, asset in spec["files"].items():
                if not matches(root / "models/image-background/BiRefNet" / filename, asset):
                    raise RuntimeError(f"透明背景模型文件缺失或损坏：{filename}")
            dependency = load_dependency_manifest(root)
            target = root / "outputs/runtime/image-background-python" / dependency["version"]
            if not _valid_tree(target, dependency["archive"], "python/"):
                raise RuntimeError("透明背景隔离依赖缺失或损坏")
    return backend_python_path(root)


def main():
    root = Path(sys.argv[1]).resolve()
    operation = sys.argv[2]
    features = set(filter(None, sys.argv[3].split(",")))
    sys.path.insert(0, str(root))
    os.environ["PYTHONNOUSERSITE"] = "1"
    os.environ["PATH"] = str(root / "runtime/ffmpeg") + os.pathsep + os.environ.get("PATH", "")
    os.chdir(root)
    if operation == "probe":
        probe(root)
    else:
        dependencies(root, features, operation == "repair")


if __name__ == "__main__":
    main()
