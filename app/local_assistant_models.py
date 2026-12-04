"""本地 AI 助手 GGUF 目录及校验下载；适配自 H3_SalesVideo，不依赖其代码。"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
import threading
import time
import zipfile
from urllib.parse import urlsplit

import httpx

from . import assistant_gpu_runtime as gpu_runtime
from .config import ROOT_DIR
from .local_assistant_variants import EXISTING, FAMILIES, PROJECTORS, SOURCES, VARIANTS
from .model_download_network import user_proxy, valid_partial_response
DATA_DIR = ROOT_DIR / "data"

ROOT = Path(os.getenv("MINIMAX_ASSISTANT_MODEL_DIR") or DATA_DIR / "assistant-models")
LOCAL_BASE = "local://assistant"
ASSETS = {
    "qwen3-4b-instruct": {
        "name": "Qwen3 4B Instruct · 轻量", "filename": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        "size": 2497281120, "sha256": "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597",
        "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF", "revision": "a06e946bb6b655725eafa393f4a9745d460374c9",
        "modelscope": ("unsloth/Qwen3-4B-Instruct-2507-GGUF", "0b0406b39725d752255ffeb48f102c66f98e14aa"),
        "description": "中文图片与视频提示词优化；约 2.5 GB。", "license": "Apache-2.0",
    },
    "qwen3-8b": {
        "name": "Qwen3 8B", "filename": "Qwen3-8B-Q4_K_M.gguf",
        "size": 5027784512, "sha256": "120307ba529eb2439d6c430d94104dabd578497bc7bfe7e322b5d9933b449bd4",
        "repo": "unsloth/Qwen3-8B-GGUF", "revision": "a6adef130ffb23ddaf1a62fec9dced968c9bc482",
        "modelscope": ("unsloth/Qwen3-8B-GGUF", "c2f559f08ee5632ae0584b99606fd90a4922a805"),
        "description": "较大剧本与复杂情节；约 5 GB，推理时需要更多内存。", "license": "Apache-2.0",
    },
    # 推荐模型沿用目录中的相对顺序。
    "qwen35-9b-heretic": {
        "name": "Qwen3.5-9B Heretic v2 · Q4_K_M", "filename": "Qwen3.5-9B-heretic-v2-Q4_K_M.gguf",
        "remote_filename": "assistant-models/qwen35-9b-heretic-v2/Qwen3.5-9B-heretic-v2-Q4_K_M.gguf",
        "size": 5629108960, "sha256": "3fb4ff4ec36d18760234a02235b261b2cae89efd36e5f769b65b4c1d6aa1fc44",
        "modelscope": ("jiangjiang419/minimaxh3", "master"),
        "description": "TPN 量化的 Heretic v2 助手模型，支持中文提示词与参考图片理解。", "license": "Apache-2.0",
        "dependencies": ["qwen35-9b-heretic-mmproj"],
        "recommended": True,
    },
    "qwen35-9b-q4": {
        "name": "Qwen3.5 9B · Q4_K_M · 推荐", "filename": "Qwen3.5-9B-Q4_K_M.gguf", "size": 5680522464,
        "sha256": "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
        "modelscope": ("unsloth/Qwen3.5-9B-GGUF", "ae90f0d1c1be2b9250b0ef68265615f6fe3c777b"),
        "description": "已实测图片、视频提示词优化与长上下文；主模型约 5.7 GB。", "license": "Apache-2.0",
        "dependencies": ["qwen35-9b-mmproj"],
        "recommended": True,
    },
    "qwen35-9b-q8": {
        "name": "Qwen3.5 9B · Q8_0", "filename": "Qwen3.5-9B-Q8_0.gguf", "size": 9527501216,
        "sha256": "096a84703a334662086e4b46b6a4dd896bad10a46f67cd84a53cfe1420b24717",
        "modelscope": ("lmstudio-community/Qwen3.5-9B-GGUF", "f80030cb4e11685609d0fd3bd87b75f2e98075b0"),
        "description": "较高精度版本，约 9.5 GB，需要更多运行内存。", "license": "Apache-2.0",
        "dependencies": ["qwen35-9b-mmproj"],
    },
    "qwen3vl-4b-q4": {
        "name": "Qwen3-VL 4B · Q4_K_M", "filename": "Qwen3-VL-4B-Instruct-Q4_K_M.gguf", "size": 2497281568,
        "sha256": "aa18af1fdda59081005319536eebff9406d556ce8a753d9a3aa81cf635eadde7",
        "modelscope": ("lmstudio-community/Qwen3-VL-4B-Instruct-GGUF", "a7554261b858ba0f9a85d7602e9e3f370884035e"),
        "description": "轻量的中文剧本助手模型，约 2.5 GB；配套 mmproj 就绪后支持参考图片观察。", "license": "Apache-2.0",
        "dependencies": ["qwen3vl-4b-mmproj"],
    },
    "qwen3vl-4b-q8": {
        "name": "Qwen3-VL 4B · Q8_0", "filename": "Qwen3-VL-4B-Instruct-Q8_0.gguf", "size": 4280406048,
        "sha256": "bb77131c3fa39a1e8edce1bd9a65f49cfaa4502d5fda7bbee2671dcca468f206",
        "modelscope": ("lmstudio-community/Qwen3-VL-4B-Instruct-GGUF", "a7554261b858ba0f9a85d7602e9e3f370884035e"),
        "description": "较高精度的 4B 助手模型，约 4.3 GB。", "license": "Apache-2.0",
        "dependencies": ["qwen3vl-4b-mmproj"],
    },
    "glm46v-flash-q6": {
        "name": "GLM-4.6V Flash · Q6_K", "filename": "GLM-4.6V-Flash-Q6_K.gguf", "size": 8266646240,
        "sha256": "3b5f1fdb9fe9879072ad65bdcdaca1c9c3cfebbf1e735f4cdc6f8d4516dcdfad",
        "modelscope": ("lmstudio-community/GLM-4.6V-Flash-GGUF", "e2ac8d7cbff4a681c34a2f7f117578d2b32b5251"),
        "description": "中文叙事与文本分析模型，约 8.3 GB。", "license": "MIT",
        "dependencies": ["glm46v-mmproj"],
    },
    "qwen35-9b-mmproj": {
        "name": "Qwen3.5 9B 视觉组件", "filename": "Qwen3.5-9B-mmproj-F16.gguf",
        "remote_filename": "mmproj-F16.gguf", "size": 918166080,
        "sha256": "f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f",
        "modelscope": ("unsloth/Qwen3.5-9B-GGUF", "ae90f0d1c1be2b9250b0ef68265615f6fe3c777b"),
        "description": "与 Qwen3.5 9B 配套，用于理解参考图片和视频抽帧。", "license": "Apache-2.0", "kind": "projector",
    },
    "qwen35-9b-heretic-mmproj": {
        "name": "Qwen3.5-9B Heretic v2 视觉组件", "filename": "mmproj-Qwen3.5-9B-heretic-v2-F16.gguf",
        "remote_filename": "assistant-models/qwen35-9b-heretic-v2/mmproj-Qwen3.5-9B-heretic-v2-F16.gguf",
        "size": 918165440, "sha256": "43dad9495c42318f05f474fc704193d552eb462607de1d6e91359191aa4be739",
        "modelscope": ("jiangjiang419/minimaxh3", "master"),
        "description": "Heretic v2 配套 F16 视觉投影器，用于理解参考图片和视频抽帧。", "license": "Apache-2.0",
        "kind": "projector",
    },
    "qwen3vl-4b-mmproj": {
        "name": "Qwen3-VL 4B 视觉组件", "filename": "mmproj-Qwen3-VL-4B-Instruct-F16.gguf",
        "size": 836180160, "sha256": "1b70e983d69dd424eb16e0ed2104d0b2a58bf01d866657f4de5da6c963620f19",
        "modelscope": ("lmstudio-community/Qwen3-VL-4B-Instruct-GGUF", "a7554261b858ba0f9a85d7602e9e3f370884035e"),
        "description": "与 Qwen3-VL 4B 配套，用于理解参考图片和视频抽帧。", "license": "Apache-2.0", "kind": "projector",
    },
    "glm46v-mmproj": {
        "name": "GLM-4.6V Flash 视觉组件", "filename": "mmproj-GLM-4.6V-Flash-F16.gguf",
        "size": 1786959488, "sha256": "da368b2f2283087aba599dba61afa7631f987d0140afc6dba4ea869a3d6d7c02",
        "modelscope": ("lmstudio-community/GLM-4.6V-Flash-GGUF", "e2ac8d7cbff4a681c34a2f7f117578d2b32b5251"),
        "description": "与 GLM-4.6V Flash 配套，用于理解参考图片和视频抽帧。", "license": "MIT", "kind": "projector",
    },
    "llama-runtime": {
        "name": "本地推理组件", "filename": "llama-b12559-bin-win-cpu-x64.zip", "size": 24876565,
        "modelscope": ("jiangjiang419/minimaxh3", "master"),
        "remote_filename": "assistant-deps/b12559-win-cpu-x64-1/llama-b12559-bin-win-cpu-x64.zip",
        "sha256": "2f3dcb3aea4f52bf734f52040d2a688bdd76c2f762ae200a159646b37d84e393",
        "urls": ["https://github.com/ggml-org/llama.cpp/releases/download/b12559/llama-b12559-bin-win-cpu-x64.zip"],
        "description": "下载此独立组件即可使用 CPU 解析，无需其他工作台。", "license": "MIT", "kind": "runtime",
    },
    gpu_runtime.ASSET_ID: gpu_runtime.ASSET,
}

for asset_id, (family_id, version) in EXISTING.items():
    ASSETS[asset_id].update(version_group=family_id, version=version)

# 已发布的两个 Qwen3.5 Q4 继续使用已验证的魔塔直连地址。
for asset_id in ("qwen35-9b-q8", "qwen3vl-4b-q4", "qwen3vl-4b-q8", "glm46v-flash-q6",
                 "qwen35-9b-mmproj", "qwen3vl-4b-mmproj", "glm46v-mmproj"):
    spec = ASSETS[asset_id]
    repo = spec["modelscope"][0]
    spec.update(repo=repo, revision=SOURCES[repo])

for family_id, id_prefix, filename_prefix, repo, projector, variants in VARIANTS:
    for version, size, sha256, mirror_revision in variants:
        asset_id = f"{id_prefix}-{version.lower().replace('_', '-')}"
        filename = f"{filename_prefix}-{version}.gguf"
        ASSETS[asset_id] = {
            "name": f"{FAMILIES[family_id]} · {version}", "filename": filename,
            "size": size, "sha256": sha256, "license": "MIT" if family_id.startswith("glm46v-") else "Apache-2.0",
            "description": "支持文字提示词优化与参考图片理解。" if projector else "支持中文图片与视频提示词优化。",
            "version_group": family_id, "version": version, "dependencies": [projector] if projector else [],
            "repo": repo, "revision": SOURCES[repo], "modelscope": (repo, mirror_revision),
            "probe_modelscope": mirror_revision == "master",
        }
        if family_id == "qwen35-9b-heretic":
            ASSETS[asset_id].update(
                modelscope=("jiangjiang419/minimaxh3", "master"),
                modelscope_filename=f"assistant-models/qwen35-9b-heretic-v2/{filename}",
                probe_modelscope=True,
            )

for asset_id, name, repo, remote_name, filename, license_name, size, sha256, mirror_revision in PROJECTORS:
    ASSETS[asset_id] = {
        "name": name, "filename": filename, "remote_filename": remote_name,
        "size": size, "sha256": sha256, "license": license_name,
        "description": "用于理解参考图片和视频抽帧。", "kind": "projector",
        "repo": repo, "revision": SOURCES[repo], "modelscope": (repo, mirror_revision),
        "probe_modelscope": mirror_revision == "master",
    }

_lock = threading.RLock()
_tasks = {}
_directory_cache = (0, [], [])


def _read(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def _target(asset_id):
    return ROOT / ASSETS[asset_id]["filename"]


def _verified(asset_id):
    path = _target(asset_id)
    receipt = _read(path.with_suffix(".verified.json"))
    try:
        stat = path.stat()
        return stat.st_size == ASSETS[asset_id]["size"] and receipt == {
            "sha256": ASSETS[asset_id]["sha256"], "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    except OSError:
        return False


def _lmstudio_runtime():
    root = Path.home() / ".lmstudio/extensions/backends"
    if os.name != "nt" or not shutil.which("nvidia-smi") or not root.is_dir():
        return None
    def version(path):
        try:
            return tuple(int(value) for value in path.name.rsplit("-", 1)[-1].split("."))
        except ValueError:
            return ()
    for directory in sorted(root.glob("llama.cpp-win-x86_64-nvidia-cuda12-avx2-*"), key=version, reverse=True):
        binary = directory / "llama-server.exe"
        manifest = _read(directory / "backend-manifest.json")
        vendors = [root / "vendor" / name for name in manifest.get("vendor_lib_package_names", []) if Path(name).name == name]
        if binary.is_file() and (directory / "ggml-cuda.dll").is_file() and any((path / "cudart64_12.dll").is_file() for path in vendors):
            return {"path": str(binary), "source": "LM Studio 本地推理组件", "gpu": True, "library_paths": [str(path) for path in vendors]}
    return None


def runtime():
    if os.name != 'nt':
        from .linux_assistant import runtime as linux_runtime
        return linux_runtime(ROOT_DIR)
    rtx = gpu_runtime.rtx_names()
    if rtx:
        return gpu_runtime.runtime(ROOT, rtx) if _verified(gpu_runtime.ASSET_ID) else None
    existing = _lmstudio_runtime()
    if existing:
        return existing
    binary = ROOT / "runtime" / "llama-server.exe"
    if _verified("llama-runtime") and binary.is_file():
        return {"path": str(binary), "source": "已下载的本地推理组件", "gpu": False}
    return None


def runtime_asset():
    if os.name != 'nt':
        return 'linux-native'
    return gpu_runtime.ASSET_ID if gpu_runtime.rtx_names() else "llama-runtime"


def _runtime_files_ready(asset_id):
    return asset_id != gpu_runtime.ASSET_ID or gpu_runtime.installed(ROOT)


def _prepare_existing_models(engine, directory_rows):
    asset_id = gpu_runtime.ASSET_ID
    if (engine or runtime_asset() != asset_id or _verified(asset_id) and _runtime_files_ready(asset_id)
            or asset_id in _tasks):
        return
    if not directory_rows and not any(_verified(key) for key, spec in ASSETS.items() if not spec.get("kind")):
        return
    state = _read(ROOT / (asset_id + ".download.json")).get("state")
    if state not in {"failed", "cancelled"}:
        start_download(asset_id)


def ensure_runtime(check=lambda: None, progress=lambda _: None):
    engine = runtime()
    if engine or runtime_asset() != gpu_runtime.ASSET_ID:
        return engine
    asset_id = gpu_runtime.ASSET_ID
    if not _verified(asset_id) or not _runtime_files_ready(asset_id):
        start_download(asset_id)
        while True:
            check()
            with _lock:
                task = _tasks.get(asset_id)
                state = dict(task["status"]) if task else _read(ROOT / (asset_id + ".download.json"))
            if not task:
                if not _verified(asset_id) or not _runtime_files_ready(asset_id):
                    raise RuntimeError(state.get("error") or "GPU 推理组件下载尚未完成，请重试")
                break
            progress(state.get("received", 0))
            task["thread"].join(timeout=.3)
    engine = runtime()
    if not engine:
        raise RuntimeError("GPU 推理组件未能识别目标 RTX 显卡，请更新 NVIDIA 显卡驱动并检查 Vulkan 是否可用")
    return engine


def directories():
    saved = _read(ROOT / "directories.json").get("directories", [])
    default = Path.home() / ".lmstudio/models"
    configured = _read(Path.home() / '.lmstudio/settings.json').get('downloadsFolder')
    detected = [str(default)] if default.is_dir() else []
    if isinstance(configured, str) and Path(configured).is_absolute() and Path(configured).is_dir():
        detected.append(configured)
    return list(dict.fromkeys([*saved, *detected]))


def add_directory(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("请输入已存在的本地模型目录绝对路径")
    with _lock:
        paths = list(dict.fromkeys([*directories(), str(path.resolve())]))
        if len(paths) > 20:
            raise ValueError("最多添加 20 个模型目录")
        _write(ROOT / "directories.json", {"directories": paths})


def gguf_info(path, *, include_template=False):
    """读取 GGUF 的基础元数据，不把投影器、嵌入模型或残缺文件列为助手模型。"""
    with path.open("rb") as file:
        if file.read(4) != b"GGUF":
            raise ValueError("不是 GGUF 模型")
        def read(fmt):
            size = struct.calcsize(fmt)
            raw = file.read(size)
            if len(raw) != size:
                raise ValueError("GGUF 文件不完整")
            return struct.unpack(fmt, raw)[0]
        def string(skip=False):
            size = read("<Q")
            if size > 16 * 1024**2:
                raise ValueError("GGUF 元数据超出范围")
            if skip:
                file.seek(size, 1)
                return None
            value = file.read(size)
            if len(value) != size:
                raise ValueError("GGUF 元数据不完整")
            return value.decode("utf-8", errors="replace")
        formats = {0:"<B",1:"<b",2:"<H",3:"<h",4:"<I",5:"<i",6:"<f",7:"<?",10:"<Q",11:"<q",12:"<d"}
        def value(kind, skip=False):
            if kind == 8:
                return string(skip)
            if kind == 9:
                subtype, length = read("<I"), read("<Q")
                if length > 2000000 or subtype == 9:
                    raise ValueError("GGUF 数组无效")
                if subtype in formats:
                    file.seek(length * struct.calcsize(formats[subtype]), 1)
                else:
                    for _ in range(length):
                        value(subtype, True)
                return None
            if kind not in formats:
                raise ValueError("GGUF 元数据类型不支持")
            return read(formats[kind])
        version, tensors, count = read("<I"), read("<Q"), read("<Q")
        if version not in {2,3} or not 1 <= tensors <= 200000 or count > 100000:
            raise ValueError("GGUF 头无效")
        info = {}
        for _ in range(count):
            key, kind = string(), read("<I")
            wanted = (key.startswith('general.') or key.endswith('context_length')
                      or include_template and key == 'tokenizer.chat_template')
            item = value(kind, skip=not wanted)
            if wanted:
                info[key] = item
        if file.tell() >= path.stat().st_size or path.stat().st_size < 1024**2:
            raise ValueError("GGUF 模型不完整")
        return info


def _directory_models(refresh=False):
    global _directory_cache
    paths = directories()
    with _lock:
        if not refresh and paths == _directory_cache[1] and time.monotonic() - _directory_cache[0] < 15:
            return _directory_cache[2]
        rows, seen = [], set()
        for root in paths:
            if not Path(root).is_dir():
                continue
            for folder, folders, files in os.walk(root, followlinks=False):
                folders[:] = [name for name in folders if not (Path(folder) / name).is_symlink() and not (Path(folder) / name).is_junction()]
                if len(Path(folder).relative_to(root).parts) >= 4:
                    folders.clear()
                for name in sorted(files):
                    if not name.lower().endswith(".gguf") or any(word in name.lower() for word in ("mmproj", "embedding", "-ocr-")):
                        continue
                    path = Path(folder) / name
                    if path.is_symlink() or str(path.resolve()) in seen:
                        continue
                    seen.add(str(path.resolve()))
                    try:
                        info = gguf_info(path)
                        architecture = str(info.get("general.architecture") or "")
                        if architecture in {"clip", "bert", "nomic-bert"}:
                            continue
                        if architecture in {"dflash", "mtp"}:
                            continue
                        rows.append({"id": "local-gguf-" + hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:20],
                            "name": path.stem, "path": str(path), "size": path.stat().st_size, "engine": "llama",
                            "architecture": architecture, "source": "本地模型目录", "ready": True, "reason": "",
                            "recommended": name == "Qwen3.5-9B-Q4_K_M.gguf" and path.stat().st_size == ASSETS["qwen35-9b-q4"]["size"]})
                    except (OSError, ValueError, struct.error):
                        continue
                if len(rows) >= 500:
                    break
        _directory_cache = time.monotonic(), paths, rows[:500]
        return _directory_cache[2]


def catalog(refresh=False):
    directory_rows = _directory_models(refresh)
    if os.name != 'nt':
        from .linux_assistant import models as public_models
        directory_rows = [*public_models(ROOT_DIR, gguf_info, refresh), *directory_rows]
    rows = []
    with _lock:
        # 安装结果和下载状态取自同一次快照，避免刚校验完成时页面失去轮询信号。
        engine = runtime()
        needed_runtime = runtime_asset()
        _prepare_existing_models(engine, directory_rows)
        active_downloads = {
            owner for task in _tasks.values() if not task["cancel"].is_set()
            for owner in task["owners"]
        }
        for asset_id, spec in ASSETS.items():
            if os.name != 'nt':
                continue
            kind = spec.get("kind", "llama")
            if kind == "runtime" and asset_id != needed_runtime:
                continue
            verified = _verified(asset_id) and _runtime_files_ready(asset_id)
            task = _tasks.get(asset_id)
            saved = _read(ROOT / (asset_id + ".download.json")) if not task else task["status"]
            state = saved.get("state", "not_downloaded")
            if not task and state in {"downloading", "verifying"}:
                state = "interrupted"
            if task and task["cancel"].is_set():
                state = "cancelling"
            elif verified:
                state = "verifying" if task else "ready"
            downloaded = verified and not task
            ready = downloaded and (asset_id == "llama-runtime" or bool(engine))
            target = _target(asset_id)
            partial = target.with_suffix(target.suffix + ".part")
            deletable = kind == "llama" and not task and asset_id not in active_downloads and (target.exists() or partial.exists())
            rows.append({"id": asset_id, "name": spec["name"], "size": spec["size"], "source": "本机下载",
                "description": spec["description"], "license": spec["license"], "engine": kind,
                "path": str(target), "downloadable": True, "downloaded": downloaded, "ready": ready,
                "state": state, "download_requested": asset_id in active_downloads,
                "received": saved.get("received", 0), "error": saved.get("error", ""),
                "deletable": deletable, "managed_copy": True,
                "recommended": spec.get("recommended", False),
                "version_group": spec.get("version_group"), "version": spec.get("version"),
                "download_source": ("优先魔塔" if spec.get("probe_modelscope") else
                                    "魔塔" if spec.get("modelscope") or asset_id == gpu_runtime.ASSET_ID else "GitHub"),
                "source_url": (gpu_runtime.ASSET["urls"][0] if asset_id == gpu_runtime.ASSET_ID else
                               "https://huggingface.co/" + spec["repo"] if spec.get("probe_modelscope") else
                               "https://modelscope.cn/models/" + spec["modelscope"][0] if spec.get("modelscope") else
                               "https://github.com/ggml-org/llama.cpp"),
                "supports_vision": bool(spec.get('dependencies')), "dependencies": spec.get('dependencies', []),
                "vision_ready": bool(spec.get('dependencies')) and all(_verified(key) for key in spec['dependencies']),
                "reason": "请先下载本地推理组件" if verified and not ready else ""})
        for row in directory_rows:
            item = dict(row)
            if item["engine"] == "llama" and not engine:
                item.update(ready=False, reason="请先下载本地推理组件")
            item.pop("python", None)
            item.pop("root", None)
            item["state"] = "ready" if item["ready"] else "unsupported"
            item["managed_copy"] = False
            rows.append(item)
        task = _tasks.get(needed_runtime)
        source = (engine or {}).get("source", "尚未安装")
        if not engine and needed_runtime == gpu_runtime.ASSET_ID:
            source = ("正在补齐 GPU 推理组件" if task else "GPU 组件已下载，未识别到目标显卡" if
                      _verified(needed_runtime) and _runtime_files_ready(needed_runtime) else "待补齐 GPU 推理组件")
    return {"models": rows, "runtime": {"ready": bool(engine), "source": source,
                                        "asset_id": needed_runtime, "preparing": bool(task),
                                        "device_name": (engine or {}).get("device_name")},
            "directory": str(ROOT), "directories": directories(),
            "families": FAMILIES}


def ready_models():
    rows = [row for row in catalog()["models"] if row["ready"] and row["engine"] == "llama"]
    return sorted(rows, key=lambda row: not row.get("recommended", False))


def get_model(model_id):
    if os.name != 'nt' and str(model_id).startswith('public-gguf-'):
        from .linux_assistant import models as public_models
        row = next((row for row in public_models(ROOT_DIR, gguf_info) if row['id'] == model_id), None)
        if row:
            return row
    if model_id in ASSETS and not ASSETS[model_id].get("kind"):
        if not _verified(model_id):
            raise ValueError("本地模型未下载完整或校验失效，请到助手模型管理重新下载")
        return {"id": model_id, "engine": "llama", "path": str(_target(model_id)), "name": ASSETS[model_id]["name"]}
    row = next((row for row in _directory_models(refresh=True) if row["id"] == model_id), None)
    if not row or not row["ready"]:
        raise ValueError((row or {}).get("reason") or "本地模型已移走或不可用，请刷新助手模型列表")
    return dict(row)


def _vision_identity(info, path):
    """匹配同一模型的语言权重与视觉投影器，量化方式可以不同。"""
    values = [info.get("general.name", ""), path.stem, info.get("general.base_model.0.name", "")]
    normalized_values = [re.sub(r"[^a-z0-9]", "", str(value).lower()) for value in values]
    for value in normalized_values[:2]:
        variant = re.search(r"qwen359b.*?heretic(v\d+)?", value)
        if variant:
            return {"qwen359bheretic" + (variant[1] or "")}
    identities = set()
    for normalized in normalized_values:
        match = re.search(r"qwen(3vl|35|38)(\d+b)", normalized)
        if match:
            identities.add(match[0])
        elif "glm46vflash" in normalized:
            identities.add("glm46vflash")
    if not identities:
        name = re.sub(r"[^a-z0-9]", "", str(info.get("general.name", "")).lower())
        if name and name not in {"model", "mmproj", "clip"}:
            identities.add(name)
    return identities


def vision_projector(row):
    """引用公共目录已匹配的投影器，或搜索模型及已登记目录；不改动共享文件。"""
    if row.get('mmproj') and Path(row['mmproj']).is_file():
        return row['mmproj']
    path = Path(row["path"])
    spec = ASSETS.get(row.get("id"), {})
    for dependency in spec.get("dependencies", []):
        if ASSETS[dependency].get("kind") == "projector" and _verified(dependency):
            return str(_target(dependency))
    identity = _vision_identity(gguf_info(path), path)
    if not identity:
        raise ValueError("无法确认当前模型的视觉组件；请使用带有配套 mmproj 的视觉模型或支持视觉输入的 API")

    def matching(paths):
        matches = []
        for candidate in paths:
            if candidate.is_symlink() or candidate.is_junction() or not candidate.is_file():
                continue
            try:
                info = gguf_info(candidate)
                if info.get("general.architecture") == "clip" and identity & _vision_identity(info, candidate):
                    matches.append(candidate)
            except (OSError, ValueError, struct.error):
                continue
        # 优先同目录；同一模型多个精度版本时选占用较小的一份。
        return str(min(matches, key=lambda item: (item.stat().st_size, str(item)))) if matches else None

    local = matching(path.parent.glob("*mmproj*.gguf"))
    if local:
        return local
    candidates = []
    for root in dict.fromkeys([str(ROOT), *directories()]):
        if not Path(root).is_dir():
            continue
        for folder, folders, files in os.walk(root, followlinks=False):
            folders[:] = [name for name in folders if not (Path(folder) / name).is_symlink() and not (Path(folder) / name).is_junction()]
            if len(Path(folder).relative_to(root).parts) >= 4:
                folders.clear()
            candidates.extend(Path(folder) / name for name in files if "mmproj" in name.lower() and name.lower().endswith(".gguf"))
    found = matching(candidates)
    if not found:
        raise ValueError("当前本地模型未找到匹配的视觉投影器（mmproj）；请将配套 GGUF 投影器放入模型目录或添加其所在目录，也可选用支持视觉输入的 API")
    return found


class DownloadCancelled(Exception):
    pass


def download_urls(spec):
    urls = []
    filename = spec.get('remote_filename', spec['filename'])
    if spec.get("modelscope"):
        repo, revision = spec["modelscope"]
        mirror_name = spec.get("modelscope_filename", filename)
        urls.append(f"https://modelscope.cn/models/{repo}/resolve/{revision}/{mirror_name}")
    urls.extend(spec.get("urls") or [])
    if spec.get("repo"):
        urls.append(f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{filename}")
    return list(dict.fromkeys(urls))


def _is_modelscope(url):
    host = urlsplit(url).hostname or ""
    return host == "modelscope.cn" or host.endswith(".modelscope.cn")


def _download_client(url):
    if _is_modelscope(url):
        return httpx.Client(timeout=45, follow_redirects=True, trust_env=False)
    if urlsplit(url).hostname == "huggingface.co":
        settings = _read(ROOT_DIR / "config/workflow-center.json").get("settings") or {}
        proxy = user_proxy(settings) or "http://127.0.0.1:7890"
        return httpx.Client(timeout=45, follow_redirects=True, trust_env=False, proxy=proxy)
    return httpx.Client(timeout=45, follow_redirects=True)


def _mirror_matches(client, spec):
    repo, revision = spec["modelscope"]
    filename = spec.get("modelscope_filename", spec.get("remote_filename", spec["filename"]))
    parent = filename.rpartition("/")[0]
    url = f"https://modelscope.cn/api/v1/models/{repo}/repo/files"
    response = client.get(url, params={"Revision": revision, "Root": parent}, timeout=8)
    if response.status_code in {404, 410}:
        return False
    response.raise_for_status()
    payload = response.json()
    data = payload.get("Data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or "Files" not in data or payload.get("Code", 200) != 200:
        raise ValueError("魔塔文件清单不可用")
    entries = data["Files"] or []
    return any(entry.get("Path") == filename and entry.get("Sha256") == spec["sha256"]
               and entry.get("Size") == spec["size"] for entry in entries)


def bundle_assets(asset_id):
    if asset_id not in ASSETS:
        raise ValueError('未知可下载模型')
    ids = [asset_id, *ASSETS[asset_id].get('dependencies', [])]
    if not ASSETS[asset_id].get("kind") and not runtime():
        ids.append(runtime_asset())
    return list(dict.fromkeys(ids))


def download_bundle(asset_id):
    with _lock:
        ids = bundle_assets(asset_id)
        if any(ASSETS[key].get("kind") == "runtime" for key in ids) and os.name != "nt":
            raise ValueError('请先安装兼容本机的 llama.cpp 推理组件；内置组件适用于 Windows x64')
        if any(key in _tasks and _tasks[key]["cancel"].is_set() for key in ids):
            raise ValueError('文件正在取消下载，请稍后继续下载')
        ROOT.mkdir(parents=True, exist_ok=True)
        remaining = 0
        for key in ids:
            if not _verified(key):
                part = _target(key).with_suffix(_target(key).suffix + '.part')
                try:
                    received = part.stat().st_size
                except FileNotFoundError:
                    received = 0
                remaining += max(0, ASSETS[key]['size'] - received)
        if shutil.disk_usage(ROOT).free < remaining + 128 * 1024**2:
            raise ValueError('模型与配套组件所需磁盘空间不足，请释放空间后重试')
        for key in ids:
            start_download(key, owner=asset_id)
    return {'accepted': True, 'assets': ids}


def cancel_bundle(asset_id):
    if asset_id not in ASSETS:
        raise ValueError('未知可下载模型')
    with _lock:
        ids = [key for key, task in _tasks.items() if asset_id in task["owners"]]
        for key in ids:
            owners = _tasks[key]["owners"]
            if len(owners) == 1:
                cancel_download(key)
            owners.remove(asset_id)
    return {'accepted': True, 'assets': ids}


def delete_copy(asset_id):
    """删除固定清单中的主模型、下载断点及校验状态。"""
    if asset_id not in ASSETS or ASSETS[asset_id].get("kind"):
        raise ValueError("只能删除本软件下载的模型副本，共享模型和配套组件会保留")
    from .local_assistant_runtime import idle_model_files
    with idle_model_files(), _lock:
        if asset_id in _tasks or any(asset_id in task["owners"] for task in _tasks.values()):
            raise ValueError("模型下载任务仍在运行，请先取消下载，等任务退出后再删除")
        target = _target(asset_id)
        files = [target, target.with_suffix(target.suffix + ".part"), target.with_suffix(".verified.json"),
                 ROOT / (asset_id + ".download.json"), ROOT / (asset_id + ".cancel")]
        # 先核对全部目标，再删除任何文件，拒绝重解析点和越界路径。
        for path in files:
            if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(ROOT.resolve()):
                raise ValueError("模型副本路径指向外部位置，未删除")
            if path.exists() and not path.is_file():
                raise ValueError("模型副本路径不是普通文件，未删除")
        removed = 0
        for path in files:
            if path.is_file():
                try:
                    size = path.stat().st_size
                    path.unlink()
                except OSError as exc:
                    raise ValueError("删除模型文件失败，请检查文件占用和目录权限后重试") from exc
                removed += size
        return {"deleted": True, "deleted_bytes": removed}


def _unpack_runtime(path, asset_id):
    gpu = asset_id == gpu_runtime.ASSET_ID
    required = gpu_runtime.REQUIRED if gpu else ("llama-server.exe",)
    target = gpu_runtime.runtime_dir(ROOT) if gpu else ROOT / "runtime"
    with tempfile.TemporaryDirectory(prefix="runtime-staging-", dir=ROOT) as folder:
        staging = Path(folder)
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                if entry.is_dir():
                    continue
                name = Path(entry.filename.replace("\\", "/"))
                if name.is_absolute() or ".." in name.parts or ":" in entry.filename:
                    raise ValueError("推理组件压缩包路径无效")
                if name.suffix.lower() not in {".exe", ".dll"} and not name.name.startswith("LICENSE"):
                    continue
                with archive.open(entry) as source, (staging / name.name).open("wb") as file:
                    shutil.copyfileobj(source, file)
        if not all((staging / name).is_file() for name in required):
            raise ValueError("压缩包缺少推理组件")
        target.mkdir(parents=True, exist_ok=True)
        for file in staging.iterdir():
            file.replace(target / file.name)


def _download(asset_id, task):
    spec = ASSETS[asset_id]
    target = _target(asset_id)
    partial = target.with_suffix(target.suffix + ".part")
    def check():
        if task["cancel"].is_set() or (ROOT / (asset_id + ".cancel")).exists():
            raise DownloadCancelled()
    def update(state, received=0, error=""):
        with _lock:
            task["status"] = {"state": state, "received": received, "error": error}
            _write(ROOT / (asset_id + ".download.json"), task["status"])
    try:
        ROOT.mkdir(parents=True, exist_ok=True)
        if asset_id == gpu_runtime.ASSET_ID and _verified(asset_id):
            update("verifying", spec["size"])
            with _lock:
                check()
                _unpack_runtime(target, asset_id)
                update("ready", spec["size"])
            return
        needed = max(0, spec["size"] - (partial.stat().st_size if partial.exists() else 0))
        if shutil.disk_usage(ROOT).free < needed + 128 * 1024**2:
            raise ValueError("模型目录所在磁盘空间不足")
        urls = download_urls(spec)
        if not partial.exists() or partial.stat().st_size != spec["size"]:
            last_error = None
            for url in urls:
                check()
                is_mirror = _is_modelscope(url)
                try:
                    offset = partial.stat().st_size if partial.exists() else 0
                    if offset > spec["size"]:
                        partial.unlink()
                        offset = 0
                    headers = {"Accept-Encoding": "identity"}
                    if offset:
                        headers["Range"] = f"bytes={offset}-"
                    with _download_client(url) as client:
                        if is_mirror and spec.get("probe_modelscope") and not _mirror_matches(client, spec):
                            continue
                        check()
                        with client.stream("GET", url, headers=headers) as response:
                            if is_mirror and response.status_code in {404, 410} and url != urls[-1]:
                                # 文件链接失效时重新核对清单，避免 CDN 短时故障触发代理。
                                if not spec.get("modelscope") or not _mirror_matches(client, spec):
                                    continue
                            response.raise_for_status()
                            if offset and valid_partial_response(response.status_code, response.headers, offset, spec["size"]):
                                pass
                            elif response.status_code == 206 or (response.headers.get("Content-Range") and
                                    not valid_partial_response(response.status_code, response.headers, 0, spec["size"])):
                                raise ValueError("下载服务器返回了错误的续传范围")
                            else:
                                offset = 0
                                length = response.headers.get("Content-Length")
                                if length and int(length) != spec["size"]:
                                    raise ValueError("下载服务器返回的文件大小不匹配")
                            received, last_update = offset, 0
                            update("downloading", received)
                            with partial.open("ab" if offset else "wb") as file:
                                for block in response.iter_bytes(1024 * 1024):
                                    check()
                                    received += len(block)
                                    if received > spec["size"]:
                                        raise ValueError("下载文件超过预期大小")
                                    file.write(block)
                                    if time.monotonic() - last_update > .5:
                                        update("downloading", received)
                                        last_update = time.monotonic()
                    if partial.stat().st_size != spec["size"]:
                        raise ValueError("下载文件不完整，可重试继续下载")
                    last_error = None
                    break
                except (httpx.HTTPError, OSError, ValueError) as exc:
                    last_error = exc
                    if is_mirror:
                        raise ValueError(f"魔塔直连下载未完成（{type(exc).__name__}），请稍后从魔塔重试") from exc
            if last_error:
                raise ValueError(f"下载失败：{type(last_error).__name__}，请检查网络后重试") from last_error
        update("verifying", spec["size"])
        digest = hashlib.sha256()
        with partial.open("rb") as file:
            for block in iter(lambda: file.read(4 * 1024**2), b""):
                check()
                digest.update(block)
        with _lock:
            check()
            if digest.hexdigest() != spec["sha256"]:
                partial.unlink()
                raise ValueError("模型 SHA-256 校验失败，已丢弃损坏的下载，请重新下载")
            if spec.get("kind") == "runtime":
                _unpack_runtime(partial, asset_id)
            partial.replace(target)
            stat = target.stat()
            _write(target.with_suffix(".verified.json"), {"sha256": spec["sha256"], "size": stat.st_size, "mtime_ns": stat.st_mtime_ns})
            update("ready", spec["size"])
    except DownloadCancelled:
        update("cancelled", partial.stat().st_size if partial.exists() else 0)
    except Exception as exc:
        with _lock:
            received = partial.stat().st_size if partial.exists() else 0
            if task["cancel"].is_set():
                update("cancelled", received)
            else:
                update("failed", received, str(exc)[:240])
    finally:
        with _lock:
            _tasks.pop(asset_id, None)


def start_download(asset_id, *, owner=None):
    if asset_id not in ASSETS:
        raise ValueError("未知可下载模型")
    if ASSETS[asset_id].get("kind") == "runtime" and os.name != "nt":
        raise ValueError("此推理组件适用于 Windows x64")
    with _lock:
        if asset_id in _tasks:
            task = _tasks[asset_id]
            if task["cancel"].is_set():
                raise ValueError('文件正在取消下载，请稍后继续下载')
            task["owners"].add(owner or asset_id)
            return
        if _verified(asset_id) and _runtime_files_ready(asset_id):
            return
        (ROOT / (asset_id + ".cancel")).unlink(missing_ok=True)
        task = {"cancel": threading.Event(), "owners": {owner or asset_id},
                "status": {"state": "downloading", "received": 0}}
        _tasks[asset_id] = task
        thread = threading.Thread(target=_download, args=(asset_id, task), daemon=True, name="analysis-model-download")
        task["thread"] = thread
        thread.start()


def cancel_download(asset_id):
    if asset_id not in ASSETS:
        raise ValueError("未知可下载模型")
    with _lock:
        ROOT.mkdir(parents=True, exist_ok=True)
        (ROOT / (asset_id + ".cancel")).touch()
        if asset_id in _tasks:
            _tasks[asset_id]["cancel"].set()


def shutdown():
    with _lock:
        tasks = list(_tasks.values())
        for task in tasks:
            task["cancel"].set()
    for task in tasks:
        task["thread"].join(timeout=1)
