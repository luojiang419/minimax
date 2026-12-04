"""启动本地 H3 前，从固定魔塔清单补齐插件和必要的后端兼容依赖。"""
from __future__ import annotations

import hashlib
import json
import platform
import re
import shutil
import sys
import tempfile
from importlib import metadata
from pathlib import Path

from .clone_depth_runtime import download_verified, safe_extract
from .process_lock import InterProcessLock
from .python_runtime import windows_x64_python


def load_manifest(root: Path, manifest_name: str | None = None) -> dict:
    if manifest_name is None:
        manifest_name = "scripts/h3-dependencies.json"
        marker = root / "outputs/runtime/qwen-compat-active.json"
        candidate = root / "scripts/qwen21-dependencies.json"
        if marker.is_file() and candidate.is_file():
            try:
                active = json.loads(marker.read_text(encoding="utf-8"))
                feature = json.loads(candidate.read_text(encoding="utf-8"))
                if active.get("version") == feature.get("version"):
                    return feature
            except (OSError, ValueError):
                pass
    return json.loads((root / manifest_name).read_text(encoding="utf-8"))


def backend_python_path(root: Path, manifest: dict | None = None) -> Path | None:
    from .arm_compat import preserved_backend
    if preserved_backend(root, root / 'vendor/ComfyUI'):
        return None  # 已验证的 x64 兼容快照不混入另一版 PyTorch/CUDA 覆盖层。
    manifest = manifest or load_manifest(root)
    target = root / "outputs/runtime/h3-python" / manifest["version"]
    marker = target / "ready.json"
    try:
        if json.loads(marker.read_text(encoding="utf-8")).get("sha256") == manifest["backend"]["sha256"]:
            return target
    except (OSError, ValueError):
        pass
    return None


def _version(path: Path) -> tuple[int, ...]:
    try:
        match = re.search(r'__version__\s*=\s*[\'"]([\d.]+)', path.read_text(encoding="utf-8"))
        return tuple(map(int, match[1].split("."))) if match else ()
    except OSError:
        return ()


def _matches(path: Path, digest: str) -> bool:
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest


def _paths(spec: dict, prefix: str = ""):
    for relative, digest in spec["files"].items():
        normalized = relative.replace("\\", "/")
        if ":" in normalized or normalized.startswith("/") or ".." in normalized.split("/"):
            raise ValueError("H3 依赖清单包含非法路径")
        if normalized.startswith(prefix):
            yield normalized[len(prefix):], digest


def _valid_tree(target: Path, spec: dict, prefix: str = "") -> bool:
    files = list(_paths(spec, prefix))
    replacements = {}
    root = Path(__file__).resolve().parents[1]
    if target.resolve() == (root / 'vendor/ComfyUI').resolve() and (root / 'scripts/minimax-image-dependencies.json').is_file():
        from .minimax_image_dependencies import load
        replacements = load(root)['archive']['files']
    return bool(files) and all(_matches(target / name, digest) or (name in replacements and _matches(target / name, replacements[name])) for name, digest in files)



def _copy_verified(source: Path, target: Path, entries) -> None:
    for relative, digest in entries:
        src = source / relative
        if not _matches(src, digest):
            raise ValueError(f"H3 依赖文件校验失败：{relative}")
    for relative, digest in entries:
        src, dst = source / relative, target / relative
        if _matches(dst, digest):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        temporary = dst.with_name(dst.name + ".h3-installing")
        shutil.copy2(src, temporary)
        temporary.replace(dst)


def prepare_h3_startup(root: Path, comfy_dir: Path, emit, before_install) -> None:
    from .arm_compat import prepare_optional_dependencies
    from .external_models import atomic_json

    def prepare():
        prepare_h3_dependencies(root, comfy_dir, emit, before_install)
        prepare_optional_dependencies(comfy_dir, emit)

    version_path = root / 'web/studio/version.json'
    local_backend = comfy_dir.resolve() == (root / 'vendor/ComfyUI').resolve() and (comfy_dir / 'main.py').is_file()
    if not version_path.is_file() or not local_backend or sys.platform == 'linux' and (root / 'scripts/h3-linux-dependencies.json').is_file():
        prepare()
        return

    version = json.loads(version_path.read_text(encoding='utf-8'))['version']
    runtime = root / 'outputs/runtime'
    marker = runtime / 'h3-startup-check.json'
    with InterProcessLock(runtime / 'h3-startup-check.lock', timeout_seconds=1200):
        if marker.is_file() and json.loads(marker.read_text(encoding='utf-8')).get('version') == version:
            return
        prepare()
        atomic_json(marker, {'version': version})


def prepare_h3_dependencies(root: Path, comfy_dir: Path, emit=lambda *_: None, before_install=lambda: None,
                            manifest_name: str | None = None, *, include_vsa: bool = False) -> bool:
    """校验、下载、安装按顺序执行；调用方在修改运行中的后端前确认归属及空闲。"""
    root, comfy_dir = root.resolve(), comfy_dir.resolve()
    from .arm64_runtime import prepare_dependencies as prepare_arm64
    native_changed = prepare_arm64(root, comfy_dir, emit, before_install)
    if native_changed is not None:
        if include_vsa:
            raise RuntimeError('创14 ARM64 当前使用原生 SDPA；VSA 专用环境尚未通过此机型验收')
        return native_changed
    if sys.platform=='linux' and (root/'scripts/h3-linux-dependencies.json').is_file():
        from .linux_dependencies import prepare_linux_dependencies
        return prepare_linux_dependencies(root,comfy_dir,emit,before_install)
    if comfy_dir != root / "vendor/ComfyUI" or not (comfy_dir / "main.py").is_file():
        return False
    from .arm_compat import preserved_backend, backend_receipt
    if preserved_backend(root, comfy_dir):
        if manifest_name and manifest_name != 'scripts/h3-dependencies.json':
            raise RuntimeError('该工作流需要新版 ComfyUI，当前 ARM 兼容后端仅已验证本地 H3 视频生成')
        from .external_models import atomic_json
        atomic_json(root / 'outputs/runtime/arm-compat-backend.json', backend_receipt(root, comfy_dir))
        emit(100, 'ARM x64 兼容环境已检查，沿用实机验证的 H3 后端与模型')
        return False
    manifest = load_manifest(root, manifest_name)
    if manifest.get("schema") != 1:
        raise RuntimeError("H3 依赖清单版本不受支持")
    # 发布清单与归档保持完整；Windows 普通/图片启动只安装本次需要的节点。
    # VSA 任务在模型准备阶段显式请求专用节点，避免清理后下次启动又装回来。
    node_spec = {**manifest["nodes"], "files": {
        name: digest for name, digest in manifest["nodes"]["files"].items()
        if include_vsa or not name.replace("\\", "/").startswith("custom_nodes/minimax_fasth3_vsa/")
    }}
    runtime = root / "outputs/runtime"
    changed = False
    with InterProcessLock(runtime / "h3-dependencies.lock", timeout_seconds=1200):
        emit(0, "正在检查本地运行环境，已有依赖不会重复下载")
        nodes_needed = bool(node_spec["files"]) and not _valid_tree(comfy_dir, node_spec)
        current_version = _version(comfy_dir / "comfyui_version.py")
        required_version = tuple(map(int, manifest["comfy_version"].split(".")))
        core_needed = current_version < required_version
        if manifest.get("backend_revision"):
            if current_version > required_version:
                raise RuntimeError("本地 ComfyUI 高于已验证的 H3 核心版本，已停止自动覆盖；请使用匹配的本地运行时")
            # 同一个上游版本也可能需要定向兼容补丁，不能只比较版本号。
            core_needed = not _valid_tree(comfy_dir, manifest["backend"], "comfy/")
        python_target = runtime / "h3-python" / manifest["version"]
        overlay = backend_python_path(root, manifest)
        python_needed = not (overlay and _valid_tree(overlay, manifest["backend"], "python/"))
        if python_needed and overlay is None:
            try:
                python_needed = any(metadata.version(name) != version for name, version in manifest["packages"].items())
            except metadata.PackageNotFoundError:
                python_needed = True
        selected = (["backend"] if core_needed or python_needed else []) + (["nodes"] if nodes_needed else [])
        if not selected:
            emit(100, "本地 H3 依赖已齐全")
            return False
        emit(0, "检测到缺失或损坏的依赖，正在准备修复")
        if (core_needed or python_needed) and (sys.version_info[:2] != (3, 12) or not windows_x64_python()):
            raise RuntimeError("H3 后端兼容包需要 Windows x64 Python 3.12，请使用随工作台分发的 Python")
        cache = runtime / "h3-downloads" / manifest["version"]
        # 先完成所有下载及逐文件校验，再停止空闲后端并安装。
        with tempfile.TemporaryDirectory(prefix="h3-install-", dir=runtime) as directory:
            staging = Path(directory)
            for key in selected:
                spec = manifest[key]
                archive = download_verified(spec["urls"], cache / f"{key}.zip", spec, emit)
                destination = staging / key
                safe_extract(archive, destination, emit, lambda: False)
                if not _valid_tree(destination, spec):
                    raise ValueError(f"H3 {key} 依赖解压校验失败")
            before_install()
            emit(0, "正在安装 H3 生成依赖")
            if core_needed:
                source = staging / "backend/comfy"
                _copy_verified(source, comfy_dir, list(_paths(manifest["backend"], "comfy/")))
                changed = True
            if python_needed:
                (python_target / "ready.json").unlink(missing_ok=True)
                _copy_verified(staging / "backend/python", python_target, list(_paths(manifest["backend"], "python/")))
                (python_target / "ready.json").write_text(json.dumps({"sha256": manifest["backend"]["sha256"]}), encoding="utf-8")
                changed = True
            if nodes_needed:
                _copy_verified(staging / "nodes", comfy_dir, list(_paths(node_spec)))
                changed = True
        emit(100, "H3 依赖已补齐，正在继续启动")
    return changed
