"""由原生维护器提取并使用目标便携 Python 执行；不依赖系统 Python。"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import shutil
import site
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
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


def load_resources():
    path = Path(__file__).with_name("resources.json")
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def extra_environment(root: Path, resources: dict, repair: bool):
    from app.clone_depth_runtime import download_verified, safe_extract
    from app.h3_dependencies import _copy_verified, _paths, _valid_tree
    spec = resources.get("support", {}).get("launcher")
    if spec is None:
        if resources.get("schema") == 2:
            raise RuntimeError("缺少完整安装环境清单")
        return None
    target = root / "outputs/runtime/launcher-python" / spec["version"]
    if not _valid_tree(target, spec["archive"], "python/"):
        if not repair:
            raise RuntimeError("完整本地创作环境缺失或损坏")
        archive = download_verified(spec["archive"]["urls"], root / "outputs/runtime/launcher-downloads" / spec["version"] / "environment.zip", spec["archive"], emit)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
            safe_extract(archive, Path(temporary), emit, lambda: False)
            _copy_verified(Path(temporary) / "python", target, list(_paths(spec["archive"], "python/")))
    # 让工作台及其后续子进程也使用此环境，而不是仅让安装器检查进程能导入。
    pth = root / "runtime/python/Lib/site-packages/minimax_full_environment.pth"
    line = f"import sys, os, site; p=os.path.normpath(os.path.join(sys.prefix, '..', '..', 'outputs', 'runtime', 'launcher-python', {spec['version']!r})); site.addsitedir(p); sys.path.insert(0, p)\n"
    if repair:
        pth.parent.mkdir(parents=True, exist_ok=True)
        pth.write_text(line, encoding="utf-8")
    elif not pth.is_file() or pth.read_text(encoding="utf-8") != line:
        raise RuntimeError("工作台的完整环境入口缺失，不能标记安装完成")
    site.addsitedir(str(target))
    sys.path.insert(0, str(target))
    return target


def verify_archive(archive: Path, target: Path):
    """对照已通过整体哈希的 ZIP 校验全部文件，不能只相信 ready 标记。"""
    with zipfile.ZipFile(archive) as source:
        for item in source.infolist():
            if item.is_dir():
                continue
            path = (target / item.filename).resolve()
            if not path.is_relative_to(target.resolve()) or ":" in item.filename:
                raise RuntimeError("依赖压缩包包含非法路径")
            if not path.is_file() or path.stat().st_size != item.file_size:
                return False
            with source.open(item) as stream, path.open("rb") as installed:
                if hashlib.file_digest(stream, "sha256").digest() != hashlib.file_digest(installed, "sha256").digest():
                    return False
    return True


def clone_environment(root: Path, resources: dict, repair: bool):
    from app.clone_aux_runtime import (
        LLAMA_REQUIRED,
        _install_llama,
        _prepare_tracking_source,
    )
    from app.clone_depth_runtime import (
        download_verified,
        matches,
        prepare_depth,
        safe_extract,
    )
    from app.h3_dependencies import _copy_verified, _paths
    manifest = resources.get("support", {}).get("clone") or json.loads((root / "scripts/clone-models.json").read_text(encoding="utf-8"))
    for key, spec in manifest["models"].items():
        if key.startswith("depth/video-depth-anything-base/"):
            continue
        if not matches(root / "models/clone" / key, spec):
            raise RuntimeError("克隆模型缺失或损坏：" + key)
    if repair:
        # ready 标记不能证明 DLL 完整；用已校验的原始包逐文件核对。
        damaged = False
        for name, spec in manifest["llama_archives"].items():
            archive = download_verified(spec["urls"], root / "vendor/clone-downloads" / name, spec, emit)
            damaged = not verify_archive(archive, root / "vendor/clone-llama") or damaged
        if damaged:
            (root / "vendor/clone-llama/ready.json").unlink(missing_ok=True)
        _install_llama(root, manifest, emit, lambda: False)
        prepare_depth(root, remove_background=True, emit=emit, person_mask_model="lite")
        quality = manifest["quality_python_dependencies"]
        archive = download_verified(quality["urls"], root / "outputs/runtime/clone-quality-downloads/clone-quality-python-1.0.0-win-py312.zip", quality, emit)
        quality_target = root / "outputs/runtime/clone-quality-pydeps" / quality["version"]
        if not verify_archive(archive, quality_target):
            safe_extract(archive, quality_target, emit, lambda: False)
            (quality_target / "ready.json").unlink(missing_ok=True)
        prepare_depth(root, remove_background=True, emit=emit, person_mask_model="quality")
        full = resources["support"]["launcher"]
        overlay = root / "outputs/runtime/launcher-python" / full["version"]
        tracking = manifest["tracking_python_source"]
        target = root / "outputs/runtime/clone-tracking-python" / tracking["version"]
        _copy_verified(overlay, target / tracking["root"], [(p, h) for p, h in _paths(full["archive"], "python/") if p.startswith("sam2/")])
        (target / "ready.json").write_text(json.dumps({"version": tracking["version"], "sha256": tracking["sha256"]}), encoding="utf-8")
        _prepare_tracking_source(root, manifest, emit, lambda: False)
    for name in LLAMA_REQUIRED:
        if not (root / "vendor/clone-llama" / name).is_file():
            raise RuntimeError("克隆分析引擎缺失：" + name)
    subprocess.run([str(root / "vendor/clone-llama/llama-server.exe"), "--version"], capture_output=True, check=True, timeout=60,
                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    for name in ("hydra", "iopath", "spandrel", "easydict", "sam2.build_sam"):
        importlib.import_module(name)
    if not repair:
        from app.clone_depth_runtime import source_runtime
        if source_runtime(root, needs_cuda=True) is None:
            raise RuntimeError("深度推理环境未通过 CUDA 验收")
    emit(100, "克隆分析、深度、分割、跟踪与超分环境已就绪")


def dependencies(root: Path, features: set[str], repair: bool, resources=None, auxiliary=True):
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
    if not auxiliary:
        return backend_python_path(root)
    if "clone" in features:
        clone_environment(root, resources or {}, repair)
    if "background" in features:
        if repair:
            from app.clone_depth_runtime import matches
            from app.image_background_runtime import (
                load_model_manifest,
                prepare_dependencies,
                prepare_model,
            )
            for filename, spec in load_model_manifest(root)["files"].items():
                source = root / "models/clone/depth/person-mask/quality-birefnet" / filename
                target = root / "models/image-background/BiRefNet" / filename
                if matches(source, spec) and not matches(target, spec):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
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


def backend_smoke(root: Path, features: set[str], *, command=None, required_nodes=None, timeout=180, models=()):
    """启动本次安装目录自己的后端，检查节点／模型注册后关闭，不提交生成任务。"""
    if required_nodes is None:
        required_nodes = {"VAELoader", "CLIPLoader", "SaveImage"}
        if "h3" in features:
            from app.config import (
                SAGE_ATTENTION_NODE_CLASS,
                TURBO_LORA_NODE_CLASS,
                UNBOUNDED_SCHEDULER_NODE_CLASS,
            )
            required_nodes |= {"UNETLoader", "MiniMaxH3ImageToVideo", "CreateVideo", "SaveVideo", SAGE_ATTENTION_NODE_CLASS, TURBO_LORA_NODE_CLASS, UNBOUNDED_SCHEDULER_NODE_CLASS}
        if "reference" in features:
            required_nodes.add("MiniMaxH3ReferenceToVideo")
        if "image" in features:
            from app.qwen_node_profile import LOADER
            required_nodes |= {LOADER, "TextEncodeQwenImage21", "QwenImage21Cache"}
        if "clone" in features:
            required_nodes |= {"MiniMaxCloneDepthControlLoader", "MiniMaxCloneDepthControlApply"}
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    comfy = root / "vendor/ComfyUI"
    args = [part.replace("{port}", str(port)) for part in command] if command else [sys.executable, "-s", "main.py", "--listen", "127.0.0.1", "--port", str(port), "--disable-auto-launch"]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path), "PYTHONNOUSERSITE": "1"}
    log = root / "outputs/launcher/comfy-smoke.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(args, cwd=comfy, env=env, stdout=output, stderr=subprocess.STDOUT,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"生成后端启动失败（{process.returncode}），日志：{log}")
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/object_info", timeout=2) as response:
                        info = json.load(response)
                    missing = required_nodes - info.keys()
                    if missing:
                        raise RuntimeError("生成节点注册不完整：" + ", ".join(sorted(missing)))
                    serialized = json.dumps(info)
                    for model in models:
                        if model["feature"] in features and model["path"].startswith("vendor/ComfyUI/models/") and json.dumps(Path(model["path"]).name) not in serialized:
                            raise RuntimeError("模型尚未注册到生成后端：" + model["path"])
                    emit(100, f"真实生成后端启动与 {len(required_nodes)} 个必要节点验收通过")
                    return {"nodes": sorted(required_nodes), "registered_nodes": len(info)}
                except (urllib.error.URLError, TimeoutError, ConnectionError):
                    time.sleep(.3)
            raise RuntimeError(f"生成后端自检超时，日志：{log}")
        finally:
            if os.name == 'nt' and process.poll() is None:
                # Windows venv 启动器可能另起真正的 Python；仅终止父进程不足以清理整个后端。
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, check=False,
                               timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
            elif process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def verify_models(root: Path, resources: dict, features: set[str]):
    from app.clone_depth_runtime import matches
    records = []
    for model in resources.get("models", []):
        if model["feature"] not in features:
            continue
        path = root / model["path"]
        emit(0, "最终模型验收：" + path.name)
        if not matches(path, model, emit=emit):
            raise RuntimeError("模型最终验收失败：" + model["path"])
        if path.suffix == ".safetensors":
            from safetensors import safe_open
            with safe_open(path, framework="pt", device="cpu") as weights:
                if not list(weights.keys()):
                    raise RuntimeError("模型权重为空：" + path.name)
        elif path.suffix == ".gguf":
            with path.open("rb") as stream:
                if stream.read(4) != b"GGUF":
                    raise RuntimeError("GGUF 模型格式无效：" + path.name)
        records.append({"path": model["path"], "sha256": model["sha256"], "size": model["size"]})
    return records


def main():
    root = Path(sys.argv[1]).resolve()
    operation = sys.argv[2]
    features = set(filter(None, sys.argv[3].split(",")))
    resources = load_resources()
    if operation == 'verify':
        (root / 'outputs/launcher/readiness.json').unlink(missing_ok=True)
        if resources.get('schema') == 2 and any(not any(m['feature'] == feature for m in resources.get('models', [])) for feature in features - {'background'}):
            raise RuntimeError('完整模型验收目录不完整，不能登记成功')
    sys.path.insert(0, str(root))
    os.environ["PYTHONNOUSERSITE"] = "1"
    os.environ["PATH"] = str(root / "runtime/ffmpeg") + os.pathsep + os.environ.get("PATH", "")
    os.chdir(root)
    if operation == "probe":
        probe(root)
    else:
        extra_environment(root, resources, operation in {"prepare", "repair"})
        dependencies(root, features, operation in {"prepare", "repair"}, resources, auxiliary=operation != "prepare")
        if operation == "verify":
            models = verify_models(root, resources, features)
            backend = backend_smoke(root, features, models=resources.get("models", []))
            receipt = root / "outputs/launcher/readiness.json"
            temporary = receipt.with_suffix(".new")
            temporary.write_text(json.dumps({"ready": True, "features": sorted(features), "models": models, "backend": backend,
                                              "profile": resources.get("profile"), "checked_at": time.time()}), encoding="utf-8")
            temporary.replace(receipt)
            emit(100, "所有所选模型、环境与生成后端验收通过")


if __name__ == "__main__":
    main()
