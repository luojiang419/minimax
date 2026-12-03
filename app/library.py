from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock
from urllib.parse import quote

from .config import WEB_OUTPUT_DIR, WORK_LIBRARY_FILE
from .directory_watch import DirectoryWatch
from .media_access import media_source_lock
from .process_lock import InterProcessLock
from .video_names import is_upscale_transfer_file, upscaled_source_stem

VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv"}


def is_upscaled_video(filename: str) -> bool:
    return upscaled_source_stem(Path(filename).stem) is not None


_VIDEO_INDEX_LOCK = Lock()
_VIDEO_INDEX: dict[str, tuple[tuple, float, tuple[tuple[Path, float], ...], DirectoryWatch]] = {}


def invalidate_video_index(output_dir: Path) -> None:
    with _VIDEO_INDEX_LOCK:
        _VIDEO_INDEX.pop(str(output_dir.resolve()), None)


def _indexed_video_files(output_dir: Path) -> tuple[tuple[Path, float], ...]:
    """目录变更通知失效缓存；时间戳与三十秒过期兜底。"""
    key = str(output_dir.resolve())
    with _VIDEO_INDEX_LOCK:
        try:
            stat = output_dir.stat()
            stamp = (stat.st_dev, stat.st_ino, stat.st_mtime_ns)
        except OSError:
            _VIDEO_INDEX.pop(key, None)
            return ()
        cached = _VIDEO_INDEX.get(key)
        now = time.monotonic()
        changed = cached[3].changed() if cached else False
        if cached and not changed and cached[0] == stamp and now - cached[1] < 30:
            return cached[2]
        watch = cached[3] if cached else DirectoryWatch(output_dir)
        files = []
        try:
            with os.scandir(output_dir) as candidates:
                for entry in candidates:
                    if Path(entry.name).suffix.lower() not in VIDEO_SUFFIXES:
                        continue
                    try:
                        if entry.is_file():
                            files.append((Path(entry.path), entry.stat().st_mtime))
                    except OSError:
                        continue
        except OSError:
            _VIDEO_INDEX.pop(key, None)
            return ()
        files.sort(key=lambda entry: (entry[1], entry[0].name.casefold()), reverse=True)
        snapshot = tuple(files)
        if len(_VIDEO_INDEX) >= 8:
            _VIDEO_INDEX.pop(next(iter(_VIDEO_INDEX)))
        _VIDEO_INDEX[key] = (stamp, now, snapshot, watch)
        return snapshot


@dataclass
class WorkItem:
    id: str
    output: str
    filename: str
    prompt: str
    resolution: str
    duration: float
    steps: int
    seed: int | None
    mode: str
    first_frame: str | None
    last_frame: str | None
    reference_images: list[str]
    reference_videos: list[str]
    reference_audios: list[str]
    created_at: float
    completed_at: float
    elapsed_seconds: float
    user_brief: str = ""
    prompt_plan: dict | None = None


class WorkLibrary:
    def __init__(self) -> None:
        self._lock = Lock()
        WEB_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        WORK_LIBRARY_FILE.parent.mkdir(parents=True, exist_ok=True)

    def add(self, item: WorkItem) -> None:
        with self._lock, self._write_lock():
            items = self._read(recover=True)
            items.insert(0, asdict(item))
            self._write(items[:200])
        invalidate_video_index(WEB_OUTPUT_DIR)

    def list(self) -> list[dict]:
        with self._lock:
            return self._read()

    def list_videos(self, offset: int = 0, limit: int = 100, order: str = "desc", *, allowed_outputs: set[str] | None = None, query: str = "", extra_items: list[dict] | None = None, include_videos: bool = True, upscaled_only: bool = False, ratings: dict[str, int] | None = None, rating: int | None = None) -> dict:
        with self._lock:
            works = self._read()
        return paginate_video_files(WEB_OUTPUT_DIR, works, offset=offset, limit=limit, order=order, allowed_outputs=allowed_outputs, query=query, extra_items=extra_items, include_videos=include_videos, upscaled_only=upscaled_only, ratings=ratings, rating=rating)

    def count_videos(self) -> int:
        return count_video_files(WEB_OUTPUT_DIR)

    def delete(self, work_id: str, fallback: dict | None = None) -> bool:
        filename = work_id.removeprefix("file:") if work_id.startswith("file:") else None
        with self._lock:
            items = self._read()
            field, identity = ("filename", filename) if filename is not None else ("id", work_id)
            removed = next((item for item in items if item.get(field) == identity), None) or fallback
        if not removed:
            return False
        output_name = str(removed.get("filename", ""))
        if not output_name or Path(output_name).name != output_name or Path(output_name).suffix.lower() not in VIDEO_SUFFIXES:
            raise ValueError("作品文件名无效")
        output_file = WEB_OUTPUT_DIR / output_name
        if output_file.is_symlink():
            raise ValueError("作品文件路径无效")
        # 等待转码时不持有作品库锁。取得文件锁后重新读取，保留并发新增的记录。
        with media_source_lock(output_file), self._lock, self._write_lock():
            remaining = self._read(recover=True)
            if output_file.is_symlink() or not _is_inside(output_file.resolve(), WEB_OUTPUT_DIR.resolve()):
                raise ValueError("作品文件路径无效")
            updated = [item for item in remaining if item.get("filename") != output_name]
            if updated != remaining:
                temporary = self._prepare_write(updated)
                try:
                    output_file.unlink(missing_ok=True)
                    temporary.replace(WORK_LIBRARY_FILE)
                finally:
                    temporary.unlink(missing_ok=True)
            else:
                output_file.unlink(missing_ok=True)
        invalidate_video_index(WEB_OUTPUT_DIR)
        return True

    def _write_lock(self) -> InterProcessLock:
        return InterProcessLock(WORK_LIBRARY_FILE.with_suffix(".lock"), timeout_seconds=5)

    def _read(self, *, recover: bool = False) -> list[dict]:
        if not WORK_LIBRARY_FILE.exists():
            return []
        try:
            data = json.loads(WORK_LIBRARY_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            if recover:
                backup = WORK_LIBRARY_FILE.with_name(f"works-corrupt-{int(time.time())}.json")
                WORK_LIBRARY_FILE.replace(backup)
            return []
        return data if isinstance(data, list) else []

    def _write(self, items: list[dict]) -> None:
        self._prepare_write(items).replace(WORK_LIBRARY_FILE)

    def _prepare_write(self, items: list[dict]) -> Path:
        tmp = WORK_LIBRARY_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        return tmp


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def count_video_files(output_dir: Path) -> int:
    return len(_indexed_video_files(output_dir))


def latest_upscaled_outputs(output_dir: Path, source_stems: set[str]) -> dict[str, str]:
    remaining = set(source_stems)
    outputs = {}
    for path, _ in _indexed_video_files(output_dir) if remaining else ():
        source_stem = upscaled_source_stem(path.stem)
        if source_stem not in remaining or path.suffix.lower() != '.mp4':
            continue
        try:
            if not path.stat().st_size:
                continue
        except FileNotFoundError:
            continue
        outputs[source_stem] = f'/outputs/{quote(path.name)}'
        remaining.remove(source_stem)
        if not remaining:
            break
    return outputs


def paginate_video_files(
    output_dir: Path,
    works: list[dict],
    offset: int = 0,
    limit: int = 100,
    order: str = "desc",
    *,
    allowed_outputs: set[str] | None = None,
    query: str = "",
    extra_items: list[dict] | None = None,
    include_videos: bool = True,
    upscaled_only: bool = False,
    ratings: dict[str, int] | None = None,
    rating: int | None = None,
) -> dict:
    from .work_ratings import validate_rating_filter
    validate_rating_filter(rating)
    ratings = ratings or {}

    def matches_rating(name):
        value = ratings.get(name, 0)
        return rating is None or (value > 0 if rating == -1 else value == rating)

    if offset < 0:
        raise ValueError("视频分页偏移不能小于 0")
    if limit < 1 or limit > 200:
        raise ValueError("作品分页数量必须在 1 到 200 之间")
    if order not in {"asc", "desc"}:
        raise ValueError("视频排序只支持 asc 或 desc")

    metadata_by_filename = {
        Path(str(item.get("filename", ""))).name: item
        for item in works
        if Path(str(item.get("filename", ""))).name
    }
    files: list[tuple[Path, float]] = []
    indexed = _indexed_video_files(output_dir) if include_videos else ()
    upscaled_sources = set()
    for path, _ in indexed:
        if (source_stem := upscaled_source_stem(path.stem)) is not None:
            try:
                if path.stat().st_size > 0:
                    upscaled_sources.add(source_stem)
            except OSError:
                continue
    for path, modified_at in indexed:
        if not matches_rating(path.name):
            continue
        if is_upscale_transfer_file(path.name) or path.stem.endswith(".partial") or (upscaled_only and not is_upscaled_video(path.name)):
            continue
        if (allowed_outputs is not None
                and f"/outputs/{quote(path.name)}" not in allowed_outputs
                and f"/outputs/{path.name}" not in allowed_outputs
                and (not query or query.casefold() not in path.name.casefold())):
            continue
        files.append((path, modified_at))
    candidates = [(modified_at, path.name.casefold(), path) for path, modified_at in files]
    needle = query.casefold()
    for item in extra_items or []:
        if not matches_rating(item["filename"]):
            continue
        if needle and not any(needle in str(item.get(key, "")).casefold() for key in ("filename", "prompt", "id", "job_id")):
            continue
        candidates.append((item["created_at"], item["filename"].casefold(), item))
    candidates.sort(key=lambda entry: (entry[0], entry[1]), reverse=order == "desc")
    total = len(candidates)
    page = candidates[offset:offset + limit]
    items = []
    for modified_at, _, path in page:
        if isinstance(path, dict):
            items.append({**path, "rating": ratings.get(path["filename"], 0)})
            continue
        metadata = metadata_by_filename.get(path.name, {})
        completed_at = metadata.get("completed_at")
        generated_at = float(completed_at) if isinstance(completed_at, (int, float)) else modified_at
        item = dict(metadata)
        item.update(
            {
                "id": metadata.get("id") or f"file:{path.name}",
                "filename": path.name,
                "output": f"/outputs/{quote(path.name)}",
                "created_at": generated_at,
                "thumbnail_version": str(modified_at),
                "has_metadata": bool(metadata),
                "media_type": "video",
                "isUpscaleVariant": is_upscaled_video(path.name),
                "has_upscaled": path.stem in upscaled_sources,
                "rating": ratings.get(path.name, 0),
            }
        )
        items.append(item)

    next_offset = offset + len(items)
    return {
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "next_offset": next_offset,
        "has_more": next_offset < total,
        "order": order,
    }
