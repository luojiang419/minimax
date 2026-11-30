"""作品批量操作：完整分页快照、共享串行超分队列与 ZIP 下载。"""
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4
from zipfile import ZIP_STORED, ZipFile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from .library import VIDEO_SUFFIXES, is_upscaled_video
from .video_names import upscaled_source_stem


def install_routes(app, jobs, output_dir: Path, start_upscale, upscale_status, *, work_ratings=None):
    router = APIRouter()
    batches = {}
    downloads = {}
    lock = Lock()

    def lan_work(name):
        lan = getattr(app.state, 'lan', None)
        return next((work for work in lan.store.rows('works') if work['filename'] == name), None) if lan else None

    def work_path(name):
        work = lan_work(name)
        path = Path(work['local_path']) if work else output_dir / name
        folder = Path(work['local_path']).parent if work else output_dir
        if not path.is_file() or path.resolve().parent != folder.resolve():
            raise HTTPException(404, f"视频不存在：{name}")
        return path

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
                lan = getattr(app.state, 'lan', None)
                if lan:
                    managed = lan.store.rows('works')
                    names = {value for item in managed for value in (item['filename'], item.get('source_filename'))}
                    items = [item for item in items if item['filename'] not in names]
                    for item in managed:
                        score = (ratings or {}).get(item['filename'], 0)
                        if item['media_type'] != 'video' or kind == 'upscaled' and not item.get('isUpscaleVariant'):
                            continue
                        if query.strip().casefold() not in (item['filename'] + ' ' + item.get('prompt', '')).casefold():
                            continue
                        if rating is not None and (score == 0 if rating == -1 else score != rating):
                            continue
                        items.append(item)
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
            work_path(name)
            result.append({"filename": name})
        if not result:
            raise HTTPException(400, "请选择视频")
        return result

    @router.post("/api/upscale-batches")
    def start(payload: dict, request: Request):
        mode = payload.get("mode", "skip")
        if mode not in {"skip", "all"}:
            raise HTTPException(400, "请选择跳过已超分或全部超分")
        # 在入队前取得完整快照，避免完成新成片使分页偏移变化。
        items = [item for item in files(payload) if not is_upscaled_video(item["filename"])
                 and item["filename"].lower().endswith(".mp4")]
        from .upscale_settings import load_upscale_settings, upscale_output_suffix
        suffix = upscale_output_suffix(load_upscale_settings(output_dir.parent.parent))
        existing = set()
        if mode == "skip":
            for path in output_dir.glob("*.mp4"):
                source_stem = upscaled_source_stem(path.stem)
                try:
                    if source_stem is not None and path.is_file() and path.stat().st_size > 0:
                        existing.add(source_stem)
                except OSError:
                    continue
        records = []
        for item in items:
            name = item["filename"]
            source = Path(name)
            if source.stem in existing:
                records.append({"filename": name, "status": "skipped"})
                continue
            try:
                lan = getattr(app.state, 'lan', None)
                if lan and (lan.config.data['server_enabled'] or lan.config.data['compute_enabled'] or lan_work(name)):
                    owner = lan.session(request) or lan.owner()
                    row = lan.broker.create('upscale', {'filename': name, 'force': mode == 'all'}, owner)
                    task = {'task_id': row['id'], 'status': 'running'}
                else:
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
                    lan = getattr(app.state, 'lan', None)
                    row = lan.store.get('tasks', record['task_id']) if lan else None
                    if row:
                        item = lan.broker.present(row)
                        record.update(item)
                        record['status'] = 'running' if item['status'] == 'queued' else 'failed' if item['status'] in {'error', 'canceled'} else item['status']
                    else:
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
                    path = work_path(item['filename'])
                    zipped.write(path, arcname=path.name)
            return FileResponse(archive, media_type="application/zip", filename="upscaled-videos.zip",
                                background=BackgroundTask(archive.unlink, missing_ok=True))
        except BaseException:
            archive.unlink(missing_ok=True)
            raise

    app.include_router(router)
