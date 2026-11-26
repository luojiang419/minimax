"""按账号管理可恢复设计任务；历史缓存与作品原件分别计量。"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import time

from fastapi import APIRouter, HTTPException

from . import edit_jobs as jobs
from .submission import write_json

router = APIRouter()
RETENTION = {"none": 0, "7d": 7, "30d": 30, "forever": None}
LEASES: dict[str, dict[str, dict]] = {}
LAST_CLEANUP: dict[str, float] = {}
LEASE_SECONDS = 180


def settings() -> dict:
    path = jobs.data_root() / "history-settings.json"
    value = jobs.read(path) if path.is_file() else {}
    return {"retention": value.get("retention") if value.get("retention") in RETENTION else "forever"}


def touch_document(identifier: str) -> None:
    with jobs.LOCK:
        folder = jobs.folder("documents", identifier)
        if not (folder / "document.json").is_file():
            return
        path = folder / "history.json"
        old = jobs.read(path) if path.is_file() else {}
        now = time.time()
        write_json(path, {"created_at": old.get("created_at", now), "updated_at": now})


def files(folder: Path):
    """不跟随符号链接、Windows junction 或其他重解析点。"""
    if not folder.exists() or folder.is_symlink() or folder.is_junction() or getattr(folder.lstat(), "st_file_attributes", 0) & 0x400:
        return
    for current, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = [name for name in dirs if not Path(current, name).is_symlink() and not Path(current, name).is_junction()]
        for name in names:
            path = Path(current, name)
            if not path.is_symlink() and not (getattr(path.lstat(), "st_file_attributes", 0) & 0x400):
                yield path


def size(folder: Path) -> int:
    return sum(path.stat().st_size for path in files(folder))


def _remove(folder: Path) -> int:
    root = jobs.data_root().resolve()
    if folder.is_symlink() or folder.is_junction() or not folder.resolve().is_relative_to(root) or folder.resolve() == root:
        raise OSError("清理目标不在任务缓存目录内")
    # 任意嵌套重解析点都使整项跳过，避免 rmtree 处理未知外部路径。
    for current, dirs, names in os.walk(folder, followlinks=False):
        if any(getattr(Path(current, name).lstat(), "st_file_attributes", 0) & 0x400 or Path(current, name).is_symlink() for name in dirs + names):
            raise OSError("任务包含外部链接，已保留")
    before = size(folder)
    shutil.rmtree(folder)
    return before


def _jobs() -> list[tuple[Path, dict]]:
    result = []
    parent = jobs.data_root() / "jobs"
    if parent.is_symlink() or parent.is_junction():
        return result
    for record in (jobs.data_root() / "jobs").glob("*/job.json"):
        if record.parent.is_symlink() or record.parent.is_junction():
            continue
        try:
            result.append((record.parent, jobs.read(record)))
        except (OSError, ValueError):
            continue
    return result


def _activity(folder: Path, related: list[dict]) -> float:
    record = folder / "history.json"
    if record.is_file():
        return float(jobs.read(record).get("updated_at") or record.stat().st_mtime)
    # 迁移旧任务使用实际保存记录，不采用原图文件的继承时间。
    timestamps = [path.stat().st_mtime for path in files(folder) if path.suffix == ".json"]
    timestamps.extend(float(item.get("finished_at") or item.get("created_at") or 0) for item in related)
    return max(timestamps, default=folder.stat().st_mtime)


def protected_documents() -> set[str]:
    now = time.time()
    leases = LEASES.setdefault(str(jobs.data_root()), {})
    for client in list(leases):
        if leases[client]["until"] < now:
            del leases[client]
    protected = {identifier for lease in leases.values() for identifier in lease["documents"]}
    for folder, job in _jobs():
        if any(key in jobs.ACTIVE for key in ("job:" + folder.name, "review:" + folder.name)):
            protected.add(job.get("document_id"))
    for record in (jobs.data_root() / "analyses").glob("*/request.json"):
        if "analysis:" + record.parent.name in jobs.ACTIVE:
            protected.add(jobs.read(record).get("document_id"))
    for key in jobs.ACTIVE:
        if key.startswith("local:"):
            path = Path(key[6:])
            root = jobs.data_root() / "documents"
            if path.is_relative_to(root):
                protected.add(path.relative_to(root).parts[0])
    return protected


def _archive(folder: Path, job: dict) -> int:
    """作品管理仍使用这些 final/original 路径；仅回收编辑中间文件。"""
    if not (folder / "final.png").is_file():
        return _remove(folder)
    before = size(folder)
    if not job.get("history_archived"):
        package = folder / "submission.json"
        document = jobs.read(package).get("document", {}) if package.is_file() else {}
        job.update(history_archived=True, source_image_id=jobs.source_image_id(folder / "original.png"),
                   canvas={key: document.get(key) for key in ("width", "height")})
        write_json(folder / "job.json", job)
    for path in list(folder.iterdir()):
        if path.name in {"job.json", "final.png", "original.png", "qa.json"}:
            continue
        if path.is_dir():
            _remove(path)
        elif not path.is_symlink() and not (getattr(path.lstat(), "st_file_attributes", 0) & 0x400):
            path.unlink()
    return max(0, before - size(folder))


def cleanup(*, manual: bool = False, force: bool = False) -> dict:
    # MiniMax 的输入、输出默认永久保留，不沿用原宿主的自动过期回收。
    if not manual:
        return {"deleted_tasks": 0, "freed_bytes": 0, "skipped": []}
    with jobs.LOCK:
        root = jobs.data_root()
        now = time.time()
        if not (manual or force) and now - LAST_CLEANUP.get(str(root), 0) < 60:
            return {"deleted_tasks": 0, "freed_bytes": 0, "skipped": []}
        LAST_CLEANUP[str(root)] = now
        days = RETENTION[settings()["retention"]]
        protected = protected_documents()
        related = _jobs()
        removed, freed, skipped = [], 0, []
        for folder in (root / "documents").glob("*"):
            if not re.fullmatch(r"[a-f0-9]{12}", folder.name) or not (folder / "document.json").is_file():
                continue
            if folder.name in protected:
                continue
            entries = [(path, job) for path, job in related if job.get("document_id") == folder.name]
            try:
                if not manual and (days is None or _activity(folder, [job for _, job in entries]) > now - days * 86400):
                    continue
                # 收藏作品及其他生成结果的原图、成片独立保留，继续出现在作品管理。
                for path, job in entries:
                    freed += _archive(path, job)
                for record in (root / "analyses").glob("*/request.json"):
                    if jobs.read(record).get("document_id") == folder.name:
                        freed += _remove(record.parent)
                freed += _remove(folder)
                removed.append(folder.name)
            except (OSError, ValueError) as error:
                skipped.append({"document_id": folder.name, "reason": str(error)})
        # 未绑定参考图保留一天，保护上传后尚未来得及保存的参考图。
        used = set()
        for parent in (root / "documents", root / "jobs"):
            for path in files(parent):
                if path.suffix == ".json":
                    try:
                        used.update(re.findall(r'"([a-f0-9]{12})"', path.read_text(encoding="utf-8")))
                    except (OSError, UnicodeError):
                        pass
        for folder in (root / "references").glob("*"):
            if re.fullmatch(r"[a-f0-9]{12}", folder.name) and folder.name not in used:
                try:
                    if max((path.stat().st_mtime for path in files(folder)), default=now) < now - 86400:
                        freed += _remove(folder)
                except OSError:
                    pass
        return {"deleted_tasks": len(removed), "removed_document_ids": removed, "freed_bytes": freed, "skipped": skipped}


def summary() -> dict:
    root = jobs.data_root()
    total = size(root)
    preserved = sum(path.stat().st_size for folder, job in _jobs() if (folder / "final.png").is_file() for path in folder.iterdir()
                    if path.name in {"final.png", "original.png"} and path.is_file() and not path.is_symlink())
    return {**settings(), "total_bytes": total, "cache_bytes": max(0, total - preserved),
            "preserved_work_bytes": preserved, "protected_tasks": len(protected_documents()),
            "task_count": sum(1 for _ in (root / "documents").glob("*/document.json"))}


@router.get("/history/settings")
def get_settings():
    with jobs.LOCK:
        return settings()


@router.put("/history/settings")
def save_settings(payload: dict):
    value = payload.get("retention")
    if value not in RETENTION:
        raise HTTPException(422, "请选择不保存、七天、一个月或永久")
    with jobs.LOCK:
        jobs.data_root().mkdir(parents=True, exist_ok=True)
        write_json(jobs.data_root() / "history-settings.json", {"retention": value})
        result = cleanup(force=True)
        return {**summary(), "cleanup": result}


@router.post("/history/lease")
def lease(payload: dict):
    client = payload.get("client_id")
    identifiers = payload.get("document_ids", [])
    if not isinstance(client, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,80}", client) or not isinstance(identifiers, list) or len(identifiers) > 60 or any(not isinstance(i, str) or not re.fullmatch(r"[a-f0-9]{12}", i) for i in identifiers):
        raise HTTPException(422, "无效的任务编辑会话")
    with jobs.LOCK:
        leases = LEASES.setdefault(str(jobs.data_root()), {})
        if identifiers:
            leases[client] = {"documents": identifiers, "until": time.time() + LEASE_SECONDS}
        else:
            leases.pop(client, None)
        return cleanup(force=not identifiers)


@router.get("/history/tasks")
def tasks():
    with jobs.LOCK:
        cleanup()
        if settings()["retention"] == "none":
            return {**settings(), "tasks": []}
        related = _jobs()
        result = []
        for record in (jobs.data_root() / "documents").glob("*/document.json"):
            if record.parent.is_symlink() or record.parent.is_junction():
                continue
            try:
                document = jobs.read(record)
                identifier = record.parent.name
                entries = [job for _, job in related if job.get("document_id") == identifier and not job.get("history_archived")]
                state_path = record.parent / "local/state.json"
                state = jobs.read(state_path) if state_path.is_file() else {}
                preview = record.parent / "local" / f"composite-{state.get('revision', 0)}.png"
                result.append({"document_id": identifier, "name": document.get("name") or "设计图",
                               "updated_at": _activity(record.parent, entries), "slot_count": len(document.get("slots", [])),
                               "job_count": len(entries), "thumbnail_url": jobs.url(preview if preview.is_file() else record.parent / "original.png"),
                               "width": document["width"], "height": document["height"]})
            except (OSError, ValueError, KeyError):
                continue
        return {**settings(), "tasks": sorted(result, key=lambda item: item["updated_at"], reverse=True)}


@router.get("/history/cache")
def cache():
    with jobs.LOCK:
        cleanup()
        return summary()


@router.post("/history/cleanup")
def manual_cleanup():
    with jobs.LOCK:
        result = cleanup(manual=True)
        return {**summary(), "cleanup": result}
