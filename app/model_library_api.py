"""工作台模型管理统一命令；HTTP 与桌面进程使用同一持久化服务。"""

from __future__ import annotations

import argparse
import json
import hashlib
import os
import re
import sys
from pathlib import Path

from .model_downloads import control, enqueue, start_worker
from .workflow_library import WorkflowLibrary, references


def execute(action, args, root, *, library=None):
    if not isinstance(args, dict):
        raise ValueError("模型管理参数无效")
    library = library or WorkflowLibrary(root)
    result = {}
    if action == "state":
        jobs = library.read()["jobs"].values()
        if any(j["status"] in {"queued", "downloading", "verifying"} for j in jobs):
            from .process_lock import InterProcessLock

            try:
                with InterProcessLock(
                    library.root / "outputs/runtime/workflow-download-worker.lock", 0.01
                ):
                    pass
            except TimeoutError:
                pass
            else:
                start_worker(library)
    elif action == "settings":
        library.save_settings(
            args.get("directory", ""),
            args.get("route", "direct"),
            args.get("proxy", ""),
        )
    elif action == "resolve_drop":
        name, size, digest = (
            args.get("name"),
            args.get("size"),
            args.get("header_sha256"),
        )
        if (
            not isinstance(name, str)
            or Path(name).name != name
            or any(c in name for c in "/\\")
            or not isinstance(size, int)
            or size < 0
            or not isinstance(digest, str)
            or not re.fullmatch("[a-f0-9]{64}", digest)
        ):
            raise ValueError("拖入文件的指纹信息无效")
        data = library.read()
        candidates = {
            library.path(identifier, data) for identifier in library.definitions(data)
        }
        # 仅查找已知模型库与已登记文件所在目录，不扫描整个磁盘或跟随链接。
        from .external_models import walk_weights

        candidates.update(walk_weights(str(library.comfy / "models"), []))
        parents = {
            Path(record["path"]).parent
            for record in data["models"].values()
            if record.get("path")
        }
        if data["settings"]["directory"]:
            parents.add(Path(data["settings"]["directory"]))
        for directory in parents:
            try:
                path = directory / name
                if path.is_file():
                    candidates.add(path)
            except OSError:
                continue
        matched = []
        for path in candidates:
            try:
                if (
                    path
                    and path.name == name
                    and path.is_file()
                    and path.stat().st_size == size
                ):
                    with path.open("rb") as stream:
                        if hashlib.sha256(stream.read(65536)).hexdigest() == digest:
                            matched.append(str(path.resolve()))
            except OSError:
                continue
        matched = sorted(set(matched))
        return (
            {"path": matched[0]}
            if len(matched) == 1
            else {"needsLocation": True, "name": name, "candidates": matched}
        )
    elif action == "register":
        result["registeredID"] = library.register(
            args.get("path", ""),
            args.get("family"),
            args.get("category"),
            args.get("name", ""),
            expected_role=args.get("role"),
        )
    elif action == "save_workflow":
        result["createdID"] = library.save_workflow(
            args.get("workflow", {}), args.get("id"), apply=bool(args.get("apply"))
        )
    elif action == "default":
        library.set_default(args.get("type"), args.get("id"))
    elif action == "delete_workflow":
        with library.transaction() as data:
            identifier = args.get("id")
            if identifier not in data["workflows"]:
                raise ValueError("只能删除已创建的自定义工作流")
            data["workflows"].pop(identifier)
            for kind, selected in data["defaults"].items():
                if selected == identifier:
                    data["defaults"][kind] = (
                        "h3-default" if kind == "视频" else "qwen-default"
                    )
    elif action in {"download", "replenish"}:
        if action == "replenish":
            data = library.read()
            workflow = library.flows(data).get(args.get("id"))
            if not workflow:
                raise ValueError("工作流不存在")
            identifiers = [
                i for i in references(workflow) if not library.available(i, data)
            ]
        else:
            identifiers = args.get("ids", [])
        result.update(enqueue(library, identifiers, args.get("directories")))
    elif action in {"pause", "resume", "cancel"}:
        result.update(control(library, args.get("ids", []), action) or {})
    elif action == "remove":
        if args.get("confirmed") is not True:
            raise ValueError("请确认需要移除的模型及受影响工作流")
        library.remove(args.get("ids", []))
    elif action == "directory":
        path = Path(args.get("path") or library.comfy / "models").expanduser().resolve()
        if not args.get("path") and not path.is_dir():
            path = Path(library.comfy.anchor)
        if not path.is_dir():
            raise ValueError("文件夹不存在或不是服务主机上的目录")
        roots = (
            [
                str(Path(f"{chr(i)}:/"))
                for i in range(65, 91)
                if Path(f"{chr(i)}:/").is_dir()
            ]
            if os.name == "nt"
            else ["/"]
        )
        folders, files = [], []
        for child in sorted(path.iterdir(), key=lambda p: p.name.casefold()):
            try:
                if child.is_dir():
                    folders.append({"name": child.name, "path": str(child)})
                elif (
                    child.suffix.lower() in {".safetensors", ".gguf"}
                    and child.is_file()
                ):
                    files.append(
                        {
                            "name": child.name,
                            "path": str(child),
                            "size": child.stat().st_size,
                        }
                    )
            except OSError:
                continue
        return {
            "path": str(path),
            "parent": str(path.parent),
            "root": path.anchor,
            "roots": roots,
            "folders": folders,
            "files": files,
        }
    else:
        raise ValueError("不支持的模型管理操作")
    return {**library.state(), **result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action")
    parser.add_argument("arguments", nargs="?", default="{}")
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    options = parser.parse_args()
    try:
        print(
            json.dumps(
                execute(options.action, json.loads(options.arguments), options.root),
                ensure_ascii=False,
            )
        )
    except (ValueError, OSError, TypeError, KeyError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from error
