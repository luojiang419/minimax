"""工作流与模型位置注册表；配置和权重分离，任何磁盘的原文件都可引用。"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .external_models import atomic_json, identify, load_settings, _header
from .process_lock import InterProcessLock

FAMILY = {"Qwen2.1": "qwen21", "Krea2": "krea2", "ZImage": "zimage", "H3": "h3"}
FIELDS = {
    "main": ("图片主模型", "视频主模型", "超分模型"),
    "encoder": ("文本编码器",),
    "vae": ("VAE",),
    "audio": ("音频 VAE",),
    "ref_model": ("视频主模型",),
}
ROLES = {
    "main": "model",
    "encoder": "clip",
    "vae": "vae",
    "audio": "audio_vae",
    "ref_model": "ref_model",
}
DIRECTORIES = {
    "图片主模型": "diffusion_models",
    "视频主模型": "diffusion_models",
    "超分模型": "diffusion_models",
    "文本编码器": "text_encoders",
    "VAE": "vae",
    "音频 VAE": "vae",
    "LoRA": "loras",
}


def workflow_summary(snapshot):
    if not snapshot:
        return None
    return {
        key: snapshot.get(key)
        for key in ("id", "name", "family", "type", "steps", "cfg", "sampler", "route")
    }


def references(workflow):
    return list(
        dict.fromkeys(
            [workflow[k] for k in FIELDS if workflow.get(k)]
            + [v["id"] for v in workflow.get("loras", []) if v.get("enabled", True)]
            + workflow.get("dependencies", [])
        )
    )


def fingerprint(path: Path):
    details = path.stat()
    return {
        "bytes": details.st_size,
        "mtime_ns": details.st_mtime_ns,
        "inode": details.st_ino,
    }


def write_state(path, data):
    # Windows 短时读取不应使原子替换失败；只重试共享冲突，不掩盖磁盘错误。
    for attempt in range(10):
        try:
            atomic_json(path, data)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.02)


class WorkflowLibrary:
    def __init__(
        self, root: Path, comfy: Path | None = None, catalog: dict | None = None
    ):
        self.root = Path(root).resolve()
        self.comfy = (
            Path(
                comfy
                or os.environ.get("MINIMAX_COMFY_DIR")
                or self.root / "vendor/ComfyUI"
            )
            .expanduser()
            .resolve()
        )
        self.catalog = copy.deepcopy(
            catalog
            or json.loads(
                (self.root / "scripts/workflow-models.json").read_text(encoding="utf-8")
            )
        )
        self.file = self.root / "config/workflow-model-library.json"
        self.lock = self.root / "outputs/runtime/workflow-model-library.lock"
        self.cache_file = self.root / "outputs/runtime/workflow-model-header-cache.json"
        try:
            self.header_cache = json.loads(self.cache_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self.header_cache = {}
        if not isinstance(self.header_cache, dict):
            self.header_cache = {}
        self.new_headers = {}

    def read(self):
        if self.file.exists():
            return json.loads(self.file.read_text(encoding="utf-8"))
        return {
            "schema": 1,
            "revision": 0,
            "models": {},
            "workflows": {},
            "defaults": {"图片": "qwen-default", "视频": "h3-default"},
            "settings": {
                "directory": "",
                "route": "direct",
                "proxy": "http://127.0.0.1:7890",
            },
            "jobs": {},
            "leases": {},
        }

    @contextmanager
    def transaction(self):
        with InterProcessLock(self.lock, 30):
            data = self.read()
            yield data
            data["revision"] = data.get("revision", 0) + 1
            write_state(self.file, data)

    def definitions(self, data):
        return {
            **self.catalog["models"],
            **{
                k: v["definition"]
                for k, v in data["models"].items()
                if "definition" in v
            },
        }

    def flows(self, data):
        return {
            **{w["id"]: {**w, "builtin": True} for w in self.catalog["workflows"]},
            **data["workflows"],
        }

    def path(self, identifier, data):
        record = data["models"].get(identifier, {})
        if record.get("path"):
            return Path(record["path"])
        item = self.definitions(data).get(identifier, {})
        relative = (
            item.get("download", {}).get("relative_path")
            if item.get("download")
            else None
        )
        return self.comfy / "models" / relative if relative else None

    def available(self, identifier, data):
        if data["jobs"].get(identifier, {}).get("status") in {
            "queued",
            "downloading",
            "verifying",
        }:
            return False
        record = data["models"].get(identifier, {})
        path = self.path(identifier, data)
        if record.get("disabled") or not path or not path.is_file():
            return False
        definition = self.definitions(data).get(identifier, {})
        expected = (definition.get("download") or {}).get("size")
        details = path.stat()
        if expected and details.st_size != expected:
            return False
        try:
            key = hashlib.sha256(
                f"{path}|{details.st_size}|{details.st_mtime_ns}|{details.st_ctime_ns}|{details.st_ino}".encode()
            ).hexdigest()
            if self.header_cache.get(key) or self.new_headers.get(key):
                return True
            _header(str(path), details.st_size, details.st_mtime_ns)
            self.new_headers[key] = True
            return True
        except (ValueError, TypeError, OSError, KeyError):
            return False

    def validate(self, workflow, data, *, require_ready=False):
        if (
            not isinstance(workflow, dict)
            or not isinstance(workflow.get("family"), str)
            or not isinstance(workflow.get("type"), str)
        ):
            raise ValueError("工作流配置格式无效")
        if (
            not isinstance(workflow.get("description", ""), str)
            or len(workflow.get("description", "")) > 2000
        ):
            raise ValueError("工作流说明必须为 2000 字以内的文本")
        if not isinstance(workflow.get("loras", []), list) or any(
            not isinstance(item, dict) for item in workflow.get("loras", [])
        ):
            raise ValueError("LoRA 配置必须为组件列表")
        dependencies = workflow.get("dependencies", [])
        if (
            not isinstance(dependencies, list)
            or len(dependencies) > 100
            or any(not isinstance(i, str) for i in dependencies)
        ):
            raise ValueError("依赖资源列表无效")
        if workflow.get("route") not in {None, "auto", "FL2VA", "REF2VA"}:
            raise ValueError("工作流路线无效")
        if workflow.get("family") not in {*FAMILY, "SeedVR2"} or workflow.get(
            "type"
        ) not in {"图片", "视频", "后处理"}:
            raise ValueError("工作流架构或类型无效")
        expected_type = (
            "视频"
            if workflow["family"] == "H3"
            else "后处理"
            if workflow["family"] == "SeedVR2"
            else "图片"
        )
        if workflow["type"] != expected_type:
            raise ValueError("工作流类型与模型架构不匹配")
        if workflow["family"] == "H3" and workflow.get("cfg", 1) != 1:
            raise ValueError("H3 原生工作流使用免 CFG 引导，CFG 必须为 1")
        if workflow["type"] == "视频" and workflow.get("steps", 8) < 4:
            raise ValueError("视频工作流采样步数不能小于 4")
        if workflow["type"] == "图片" and workflow.get("steps", 8) > 80:
            raise ValueError("图片工作流采样步数不能超过 80")
        for key, minimum, maximum in [("steps", 1, 200), ("cfg", 0, 30)]:
            value = workflow.get(key, 8 if key == "steps" else 1)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not minimum <= value <= maximum
            ):
                raise ValueError("生成参数无效：" + key)
        if int(workflow.get("steps", 8)) != workflow.get("steps", 8):
            raise ValueError("采样步数必须为整数")
        if workflow.get("sampler", "Euler") not in {
            "Euler",
            "Euler ancestral",
            "euler",
            "euler_ancestral",
        }:
            raise ValueError("不支持的采样器")
        definitions = self.definitions(data)
        required = ["main", "vae"] + (
            [] if workflow["family"] == "SeedVR2" else ["encoder"]
        )
        if workflow["family"] == "H3":
            required.append("audio")
        if any(not workflow.get(key) for key in required):
            raise ValueError("请选择工作流必需的模型组件")
        if len(workflow.get("loras", [])) > 32:
            raise ValueError("每个工作流最多使用 32 个 LoRA")
        for key, categories in FIELDS.items():
            if workflow.get(key):
                item = definitions.get(workflow[key], {})
                if (
                    item.get("category") not in categories
                    or item.get("family") != workflow["family"]
                ):
                    raise ValueError("组件架构或角色不兼容：" + key)
                if (
                    key == "main"
                    and item.get("route")
                    and workflow.get("route") in {"FL2VA", "REF2VA"}
                    and item["route"] != workflow["route"]
                ):
                    raise ValueError("H3 主模型与工作流路线不匹配")
                if (
                    workflow["family"] == "H3"
                    and key == "ref_model"
                    and item.get("route") == "FL2VA"
                ):
                    raise ValueError("Ref2VA 组件位置需要使用 REF2VA 主模型")
                if (
                    workflow["family"] == "H3"
                    and key == "main"
                    and workflow.get("route") == "auto"
                    and item.get("route") == "REF2VA"
                ):
                    raise ValueError(
                        "自动路线的主模型位置需要 FL2VA；REF2VA 请放入独立的 Ref2VA 组件位置"
                    )
        for lora in workflow.get("loras", []):
            item = definitions.get(lora.get("id"), {})
            strength = lora.get("strength", 1)
            if (
                item.get("category") != "LoRA"
                or item.get("family") != workflow["family"]
            ):
                raise ValueError("LoRA 架构不匹配")
            if (
                isinstance(strength, bool)
                or not isinstance(strength, (int, float))
                or not math.isfinite(strength)
                or not -2 <= strength <= 2
            ):
                raise ValueError("LoRA 强度需为 -2～2")
            if (
                lora.get("enabled", True)
                and item.get("route")
                and workflow.get("route") in {"FL2VA", "REF2VA"}
                and item["route"] != workflow["route"]
            ):
                raise ValueError("LoRA 与工作流的 H3 路线不匹配")
            if (
                lora.get("enabled", True)
                and (lora.get("id") == "h3-turbo" or item.get("kind") == "turbo8")
                and workflow.get("steps", 8) != 8
            ):
                raise ValueError(
                    "Turbo 8-step 工作流需设置为 8 步；其他步数请禁用该加速 LoRA"
                )
        missing = [
            identifier
            for identifier in references(workflow)
            if not self.available(identifier, data)
        ]
        if require_ready and (
            missing or workflow.get("review") or workflow["family"] == "SeedVR2"
        ):
            raise ValueError(
                "工作流尚不可应用："
                + (
                    "缺少 " + "、".join(missing)
                    if missing
                    else "外部节点工作流待适配验证"
                )
            )
        return missing

    def state(self):
        data = self.read()
        active_pids = {
            lease["pid"]: self._alive(lease["pid"]) for lease in data["leases"].values()
        }
        active_leases = [
            lease for lease in data["leases"].values() if active_pids[lease["pid"]]
        ]
        models = []
        for identifier, item in self.definitions(data).items():
            record = data["models"].get(identifier, {})
            path = self.path(identifier, data)
            job = data["jobs"].get(identifier, {})
            usable = self.available(identifier, data)
            state = (
                "已下载"
                if usable
                else (
                    "已移除"
                    if record.get("disabled")
                    else "未下载"
                    if item.get("download")
                    else "待核实"
                )
            )
            if job.get("status") in {
                "queued",
                "downloading",
                "verifying",
                "paused",
                "failed",
            }:
                state = {
                    "queued": "排队中",
                    "downloading": "下载中",
                    "verifying": "校验中",
                    "paused": "已暂停",
                    "failed": "下载失败",
                }[job["status"]]
            external = bool(
                path and path.is_file() and not record.get("owned")
            ) or bool(record.get("external"))
            if usable and external:
                state = "已引用"
            download = item.get("download") or {}
            models.append(
                {
                    **item,
                    "id": identifier,
                    "state": state,
                    "external": external,
                    "location": str(path or ""),
                    "size": (download.get("size") or record.get("bytes") or 0) / 1e9
                    or None,
                    "fileName": download.get("filename") or (path.name if path else ""),
                    "downloadDirectory": record.get("directory", ""),
                    "percent": job.get("percent", 100 if usable else 0),
                    "speed": job.get("speed", 0),
                    "downloadedBytes": job.get("bytes", 0),
                    "error": job.get("error", ""),
                    "canDownload": bool(download),
                    "inUse": any(
                        identifier in lease["ids"]
                        or str(path) in lease.get("paths", [])
                        for lease in active_leases
                    ),
                }
            )
        flows = []
        for workflow in self.flows(data).values():
            try:
                missing = self.validate(workflow, data)
                status = (
                    f"缺少 {len(missing)} 项"
                    if missing
                    else "待适配验证"
                    if workflow.get("review") or workflow["family"] == "SeedVR2"
                    else "可用"
                )
            except ValueError as error:
                missing, status = [], str(error)
            native = workflow["id"] in {"qwen-default", "h3-default"}
            flows.append(
                {
                    **workflow,
                    "missing": missing,
                    "state": status + (" · 生成前补齐" if native and missing else ""),
                    "usable": status == "可用" or native,
                    "requires_runtime": not native
                    or any(i in data["models"] for i in references(workflow)),
                }
            )
        if self.new_headers:
            with InterProcessLock(self.cache_file.with_suffix(".lock"), 30):
                try:
                    cached = json.loads(self.cache_file.read_text(encoding="utf-8"))
                except (FileNotFoundError, ValueError):
                    cached = {}
                cached.update(self.new_headers)
                write_state(self.cache_file, dict(list(cached.items())[-4096:]))
        return {
            "models": models,
            "workflows": flows,
            "defaults": data["defaults"],
            "settings": data["settings"],
            "backendDirectory": str(self.comfy / "models"),
            "catalogVersion": self.catalog["version"],
            "revision": data.get("revision", 0),
        }

    @staticmethod
    def _alive(pid):
        try:
            pid = int(pid)
            if pid <= 0:
                return False
            if pid == os.getpid():
                return True
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes

                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.argtypes = [
                    wintypes.DWORD,
                    wintypes.BOOL,
                    wintypes.DWORD,
                ]
                kernel.OpenProcess.restype = wintypes.HANDLE
                kernel.GetExitCodeProcess.argtypes = [
                    wintypes.HANDLE,
                    ctypes.POINTER(wintypes.DWORD),
                ]
                kernel.CloseHandle.argtypes = [wintypes.HANDLE]
                handle = kernel.OpenProcess(0x1000, False, pid)
                if not handle:
                    return ctypes.get_last_error() == 5  # 权限不足时保守保留租约。
                try:
                    code = wintypes.DWORD()
                    return (
                        bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code)))
                        and code.value == 259
                    )
                finally:
                    kernel.CloseHandle(handle)
            os.kill(int(pid), 0)
            return True
        except (OSError, ValueError, TypeError):
            return False

    def register(self, filename, family, category, name="", *, expected_role=None):
        path = Path(filename).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() not in {".safetensors", ".gguf"}:
            raise ValueError("请选择存在的 safetensors / GGUF 模型原文件")
        role = {
            "图片主模型": "model",
            "视频主模型": "model",
            "文本编码器": "clip",
            "VAE": "vae",
            "音频 VAE": "audio_vae",
            "LoRA": "lora",
        }.get(category)
        if family not in FAMILY or not role:
            raise ValueError("该架构尚未接入本地生成；不能把未支持的文件标为可用")
        identified = identify(path, FAMILY[family])
        if family == "H3" and category == "视频主模型":
            if (
                expected_role == "main"
                and "ref_model" in identified
                or expected_role == "ref_model"
                and "ref_model" not in identified
            ):
                raise ValueError("H3 主模型路线与所选组件位置不兼容")
        accepted = {role} | (
            {"ref_model"}
            if role == "model"
            else {"turbo", "style"}
            if role == "lora"
            else set()
        )
        if not accepted.intersection(identified):
            raise ValueError("模型文件与所选架构 / 组件不兼容")
        canonical = os.path.normcase(str(path))
        with self.transaction() as data:
            identifier = next(
                (
                    key
                    for key in self.definitions(data)
                    if self.path(key, data)
                    and os.path.normcase(str(self.path(key, data).resolve()))
                    == canonical
                ),
                None,
            )
            identifier = (
                identifier
                or "local-" + hashlib.sha256(canonical.encode()).hexdigest()[:24]
            )
            existing = self.definitions(data).get(identifier)
            if existing and (
                existing["family"] != family or existing["category"] != category
            ):
                raise ValueError("该文件已登记到其他架构 / 组件，不能覆盖其身份")
            record = data["models"].get(identifier, {})
            if data["jobs"].get(identifier, {}).get("status") in {
                "queued",
                "downloading",
                "verifying",
            }:
                raise ValueError("该资源正在下载或校验，请完成或暂停后再重新引用")
            definition = existing or {
                "id": identifier,
                "family": family,
                "category": category,
                "version": "本地原文件",
                "source": "本地",
                "download": None,
            }
            definition = {
                **definition,
                "name": str(name or definition.get("name") or path.name)[:120],
            }
            if family == "H3" and category == "视频主模型":
                definition["route"] = "REF2VA" if "ref_model" in identified else "FL2VA"
            if (
                family == "H3"
                and category == "LoRA"
                and "turbo" in identified
                and "8step" in path.name.lower()
            ):
                definition["kind"] = "turbo8"
                definition["route"] = "FL2VA"
            owned = bool(record.get("owned")) and fingerprint(path) == {
                k: record.get(k) for k in ("bytes", "mtime_ns", "inode")
            }
            data["jobs"].pop(identifier, None)
            data["models"][identifier] = {
                **record,
                **fingerprint(path),
                "path": str(path),
                "definition": definition,
                "owned": owned,
                "external": not owned,
                "disabled": False,
            }
        return identifier

    def save_workflow(self, workflow, identifier=None, *, apply=False):
        allowed = {
            "name",
            "description",
            "type",
            "family",
            "main",
            "encoder",
            "vae",
            "audio",
            "ref_model",
            "steps",
            "cfg",
            "sampler",
            "loras",
            "route",
            "review",
            "dependencies",
        }
        workflow = {k: copy.deepcopy(v) for k, v in workflow.items() if k in allowed}
        if (
            not isinstance(workflow.get("name"), str)
            or not workflow["name"].strip()
            or len(workflow["name"]) > 80
        ):
            raise ValueError("请输入 1～80 字的工作流名称")
        with self.transaction() as data:
            identifier = identifier or "custom-" + uuid.uuid4().hex
            if identifier in {w["id"] for w in self.catalog["workflows"]}:
                raise ValueError("内置预设请另存为自定义工作流")
            if any(
                w["name"] == workflow["name"] and w["id"] != identifier
                for w in self.flows(data).values()
            ):
                raise ValueError("工作流名称已存在")
            self.validate(workflow, data, require_ready=apply)
            workflow.update(id=identifier, builtin=False)
            data["workflows"][identifier] = workflow
            if apply:
                if workflow["type"] not in {"图片", "视频"}:
                    raise ValueError("后处理工作流不能设为生成默认值")
                data["defaults"][workflow["type"]] = identifier
        return identifier

    def set_default(self, kind, identifier):
        with self.transaction() as data:
            workflow = self.flows(data).get(identifier)
            if not workflow or kind != workflow["type"] or kind not in {"图片", "视频"}:
                raise ValueError("请选择对应类型的生成工作流")
            self.validate(
                workflow,
                data,
                require_ready=identifier not in {"qwen-default", "h3-default"},
            )
            data["defaults"][kind] = identifier

    def save_settings(self, directory="", route="direct", proxy=""):
        if directory and not Path(directory).expanduser().is_absolute():
            raise ValueError("下载目录必须是服务主机上的完整路径")
        if route not in {"direct", "proxy"}:
            raise ValueError("下载路由无效")
        from urllib.parse import urlsplit

        if route == "proxy" and (
            urlsplit(proxy).scheme not in {"http", "https"}
            or not urlsplit(proxy).hostname
        ):
            raise ValueError("请输入有效的 HTTP / HTTPS 代理地址")
        with self.transaction() as data:
            data["settings"] = {
                "directory": str(Path(directory).expanduser().resolve())
                if directory
                else "",
                "route": route,
                "proxy": proxy,
            }

    def remove(self, identifiers):
        with self.transaction() as data:
            for identifier in identifiers:
                if identifier not in self.definitions(data):
                    raise ValueError("模型不存在")
                path = self.path(identifier, data)
                if any(
                    (identifier in lease["ids"] or str(path) in lease.get("paths", []))
                    and self._alive(lease["pid"])
                    for lease in data["leases"].values()
                ):
                    raise ValueError("该模型正在被已提交任务使用，请任务完成后再移除")
                if data["jobs"].get(identifier, {}).get("status") in {
                    "queued",
                    "downloading",
                    "verifying",
                }:
                    raise ValueError("请先暂停或取消正在下载的资源")
                record = data["models"].get(identifier, {})
                path = self.path(identifier, data)
                if (
                    path
                    and path.exists()
                    and record.get("owned")
                    and (
                        path.is_symlink()
                        or fingerprint(path)
                        != {k: record.get(k) for k in ("bytes", "mtime_ns", "inode")}
                    )
                ):
                    raise ValueError(
                        "模型文件在下载后被替换或修改，已保留原文件；请重新识别位置"
                    )
            for identifier in identifiers:
                record = data["models"].setdefault(identifier, {})
                path = self.path(identifier, data)
                if path and path.exists() and record.get("owned"):
                    if path.is_symlink() or fingerprint(path) != {
                        k: record.get(k) for k in ("bytes", "mtime_ns", "inode")
                    }:
                        raise ValueError(
                            "模型文件在下载后被替换或修改，已保留原文件；请重新识别位置"
                        )
                    path.unlink()
                record.update(disabled=True, path=str(path) if path else "")
                if identifier in data["jobs"]:
                    data["jobs"][identifier]["status"] = "removed"

    def snapshot(self, kind, identifier=None, *, lease=None):
        with self.transaction() as data:
            identifier = identifier or data["defaults"].get(kind)
            if not isinstance(identifier, str) or len(identifier) > 100:
                raise ValueError("工作流 ID 无效")
            workflow = self.flows(data).get(identifier)
            if not workflow or workflow["type"] != kind:
                raise ValueError("工作流不存在或类型不匹配，请重新选择")
            native = identifier in {"qwen-default", "h3-default"}
            if not native:
                self.validate(workflow, data, require_ready=True)
            family = FAMILY[workflow["family"]]
            settings = (
                copy.deepcopy(
                    load_settings(self.root).get(
                        family, {"path": "", "components": {}, "loras": []}
                    )
                )
                if native
                else {"path": "", "components": {}, "loras": []}
            )
            explicit = [i for i in references(workflow) if i in data["models"]]
            if native and explicit:
                if any(not self.available(i, data) for i in explicit):
                    raise ValueError("已指定的模型引用尚不可用，请先补齐或重新引用")
                if family != "h3":
                    self.validate(workflow, data, require_ready=True)
            if not native or explicit:
                for key, role in ROLES.items():
                    identifier_for_role = workflow.get(key)
                    if identifier_for_role and (
                        not native or family != "h3" or identifier_for_role in explicit
                    ):
                        if key == "main" and workflow.get("route") == "REF2VA":
                            role = "ref_model"
                        settings["components"][role] = str(
                            self.path(identifier_for_role, data)
                        )
                for item in workflow.get("loras", []):
                    if not item.get("enabled", True):
                        continue
                    if native and item["id"] not in explicit:
                        continue
                    path = str(self.path(item["id"], data))
                    if item["id"] == "krea-style":
                        settings["components"]["style"] = path
                    if (
                        item["id"] == "h3-turbo"
                        or self.definitions(data)[item["id"]].get("kind") == "turbo8"
                    ):
                        settings["components"]["turbo"] = path
                        settings["turbo_strength"] = item.get("strength", 1)
                    else:
                        definition = self.definitions(data)[item["id"]]
                        settings["loras"].append(
                            {
                                "path": path,
                                "strength": item.get("strength", 1),
                                "route": definition.get("route"),
                            }
                        )
            paths = [
                {
                    "id": i,
                    "path": str(self.path(i, data)),
                    "signature": fingerprint(self.path(i, data)),
                }
                for i in references(workflow)
                if self.available(i, data)
            ]
            if native:
                overridden = set(settings.get("components", {}).values()) | {
                    item["path"] for item in settings.get("loras", [])
                }
                for path in overridden:
                    file = Path(path)
                    if file.is_file() and path not in {p["path"] for p in paths}:
                        paths.append(
                            {
                                "id": "external-"
                                + hashlib.sha256(path.encode()).hexdigest()[:24],
                                "path": path,
                                "signature": fingerprint(file),
                            }
                        )
            if lease:
                data["leases"][lease] = {
                    "pid": os.getpid(),
                    "ids": [p["id"] for p in paths],
                    "paths": [p["path"] for p in paths],
                }
            return {
                "id": identifier,
                "name": workflow["name"],
                "family": family,
                "type": kind,
                "settings": settings,
                "steps": int(workflow.get("steps", 8)),
                "cfg": workflow.get("cfg", 1),
                "sampler": workflow.get("sampler", "Euler"),
                "route": workflow.get("route"),
                "models": paths,
                "native": native,
            }

    def pin(self, snapshot, lease):
        with self.transaction() as data:
            for item in snapshot["models"]:
                path = Path(item["path"])
                if not path.is_file() or fingerprint(path) != item["signature"]:
                    raise ValueError("模型原文件已变化，请重新检查工作流后提交")
                if item["id"] in self.definitions(data) and (
                    not self.available(item["id"], data)
                    or str(self.path(item["id"], data)) != item["path"]
                ):
                    raise ValueError("模型引用已变化，请重新提交任务")
            data["leases"][lease] = {
                "pid": os.getpid(),
                "ids": [m["id"] for m in snapshot["models"]],
                "paths": [m["path"] for m in snapshot["models"]],
            }

    def release(self, lease):
        with self.transaction() as data:
            data["leases"].pop(lease, None)
