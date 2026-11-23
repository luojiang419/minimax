"""作品批量操作：完整分页快照、共享串行超分队列与 ZIP 下载。"""
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4
from zipfile import ZIP_STORED, ZipFile

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from .library import VIDEO_SUFFIXES, is_upscaled_video


def install_routes(app, jobs, output_dir: Path, start_upscale, upscale_status, *, work_ratings=None):
    router = APIRouter()
    batches = {}
    downloads = {}
    lock = Lock()

    def snapshot(payload):
        from .work_ratings import validate_rating_filter
        try:
            rating = validate_rating_filter(payload.get("rating"))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        query = payload.get("query", "")
        kind = payload.get("media_type", "video")
        if not isinstance(query, str) or kind not in {"all", "video", "image", "upscaled"}:
            raise HTTPException(400, "作品筛选无效")
        if kind == "image":
            return []
        items, offset = [], 0
        ratings = work_ratings.snapshot() if work_ratings is not None else None
        while True:
            page = jobs.page_works(offset=offset, limit=200, query=query.strip()[:200],
                                   upscaled_only=kind == "upscaled", rating=rating,
                                   ratings=ratings)
            items.extend(page["items"])
            offset += len(page["items"])
            if offset >= page["total"] or not page["items"]:
                return items

    def files(payload):
        names = payload.get("filenames")
        if names is None:
            return snapshot(payload)
        if not isinstance(names, list) or not names or len(names) > 10000:
            raise HTTPException(400, "请选择视频（最多 10000 项）")
        result = []
        if any(not isinstance(name, str) for name in names):
            raise HTTPException(400, "视频文件名无效")
        for name in dict.fromkeys(names):
            if not name or any(c in name for c in "/\\") or Path(name).suffix.lower() not in VIDEO_SUFFIXES:
                raise HTTPException(400, "视频文件名无效")
            path = output_dir / name
            if not path.is_file() or path.resolve().parent != output_dir.resolve():
                raise HTTPException(404, f"视频不存在：{name}")
            result.append({"filename": name})
        if not result:
            raise HTTPException(400, "请选择视频")
        return result

    @router.post("/api/upscale-batches")
    def start(payload: dict):
        mode = payload.get("mode", "skip")
        if mode not in {"skip", "all"}:
            raise HTTPException(400, "请选择跳过已超分或全部超分")
        # 在入队前取得完整快照，避免完成新成片使分页偏移变化。
        items = [item for item in files(payload) if not is_upscaled_video(item["filename"])
                 and item["filename"].lower().endswith(".mp4")]
        from .upscale_settings import load_upscale_settings, upscale_output_suffix
        suffix = upscale_output_suffix(load_upscale_settings(output_dir.parent.parent))
        records = []
        for item in items:
            name = item["filename"]
            source = Path(name)
            targets = [output_dir / f"{source.stem}-2x.mp4", output_dir / f"{source.stem}-vosr2-2x.mp4"]
            targets.extend(p for p in output_dir.iterdir() if p.name.startswith(f"{source.stem}-topaz-") and p.name.endswith("-2x.mp4"))
            if mode == "skip" and any(p.is_file() and p.stat().st_size > 0 for p in targets):
                records.append({"filename": name, "status": "skipped"})
                continue
            try:
                task = start_upscale({"filename": name, "force": mode == "all"})
                records.append({"filename": name, "target": f"{source.stem}{suffix}.mp4", **task})
            except Exception as exc:
                records.append({"filename": name, "status": "failed", "error": str(exc)})
        batch_id = str(uuid4())
        with lock:
            batches[batch_id] = records
        return status(batch_id)

    @router.get("/api/upscale-batches/{batch_id}")
    def status(batch_id: str):
        with lock:
            records = batches.get(batch_id)
            if records is None:
                raise HTTPException(404, "批量任务回执已失效，请刷新作品查看成片；不要重复全部超分")
            records = [dict(item) for item in records]
        for record in records:
            if record.get("task_id"):
                try:
                    record.update(upscale_status(record["task_id"]))
                except HTTPException as exc:
                    record.update(status="failed", error=str(exc.detail))
        counts = {state: sum(item["status"] == state for item in records)
                  for state in ("running", "done", "failed", "skipped")}
        return {"batch_id": batch_id, "items": records, "total": len(records), **counts,
                "status": "running" if counts["running"] else "done"}

    @router.post("/api/works/download-batch")
    def download(payload: dict):
        items = files(payload)
        return archive_response(items)

    @router.post("/api/works/download-batches")
    def prepare_download(payload: dict):
        items = files(payload)
        if not items:
            raise HTTPException(400, "没有可下载的视频")
        ticket = str(uuid4())
        with lock:
            # 未点击的旧下载准备单不长期占用内存；没有创建 ZIP 文件。
            while len(downloads) >= 100:
                downloads.pop(next(iter(downloads)))
            downloads[ticket] = items
        return {"url": f"/api/works/download-batches/{ticket}", "total": len(items)}

    @router.get("/api/works/download-batches/{ticket}")
    def download_ticket(ticket: str):
        with lock:
            items = downloads.pop(ticket, None)
        if items is None:
            raise HTTPException(404, "下载准备单已失效，请重新下载")
        return archive_response(items)

    def archive_response(items):
        if not items:
            raise HTTPException(400, "没有可下载的视频")
        with NamedTemporaryFile(suffix=".zip", delete=False) as temporary:
            archive = Path(temporary.name)
        try:
            with ZipFile(archive, "w", compression=ZIP_STORED, allowZip64=True) as zipped:
                for item in items:
                    path = output_dir / item["filename"]
                    if path.resolve().parent != output_dir.resolve() or not path.is_file():
                        raise HTTPException(404, "部分视频已不存在，请刷新后重试")
                    zipped.write(path, arcname=path.name)
            return FileResponse(archive, media_type="application/zip", filename="upscaled-videos.zip",
                                background=BackgroundTask(archive.unlink, missing_ok=True))
        except BaseException:
            archive.unlink(missing_ok=True)
            raise

    app.include_router(router)
