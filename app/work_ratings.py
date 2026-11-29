"""作品独立星级元数据，不改写图片/视频或有条数上限的作品历史。"""
from contextlib import closing
from pathlib import Path
from threading import Lock
import sqlite3

from fastapi import APIRouter, HTTPException, Request

from .library import VIDEO_SUFFIXES


def validate_rating_filter(value):
    if value is not None and (type(value) is not int or value not in range(-1, 6)):
        raise ValueError("星级筛选必须为已标星、未标星或 1–5 星")
    return value


class WorkRatings:
    def __init__(self, path: Path):
        self.path = path
        self.lock = Lock()

    def snapshot(self) -> dict[str, int]:
        with self.lock:
            if not self.path.exists():
                return {}
            with closing(sqlite3.connect(self.path, timeout=15)) as db:
                return dict(db.execute("SELECT filename,rating FROM ratings"))

    def set_many(self, filenames: list[str], rating: int):
        if type(rating) is not int or rating not in range(6):
            raise ValueError("星级必须为 0–5，0 表示清除星级")
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS ratings (filename TEXT PRIMARY KEY, rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5))")
                if rating:
                    db.executemany("INSERT INTO ratings VALUES (?,?) ON CONFLICT(filename) DO UPDATE SET rating=excluded.rating", ((name, rating) for name in filenames))
                else:
                    db.executemany("DELETE FROM ratings WHERE filename=?", ((name,) for name in filenames))


def install_routes(app, store: WorkRatings, output_dir: Path, image_studio=None):
    router = APIRouter()

    @router.post("/api/works/ratings")
    def set_ratings(payload: dict, request: Request):
        names, rating = payload.get("filenames"), payload.get("rating")
        if not isinstance(names, list) or not names or len(names) > 10000:
            raise HTTPException(400, "请选择要标记的作品（最多 10000 项）")
        if type(rating) is not int or rating not in range(6):
            raise HTTPException(400, "星级必须为 0–5")
        if any(not isinstance(name, str) or not name or any(char in name for char in "/\\\0") for name in names):
            raise HTTPException(400, "作品文件名无效")
        names = list(dict.fromkeys(names))
        image_names = set()
        if any(Path(name).suffix.lower() not in VIDEO_SUFFIXES for name in names) and image_studio is not None:
            principal = image_studio.keys.principal(request)
            image_names = {item["filename"] for item in image_studio.work_items()
                           if principal.role != "api" or item.get("key_id") == principal.id}
        for name in names:
            lan = getattr(app.state, 'lan', None)
            if lan is not None and not request.headers.get('authorization'):
                work = next((work for work in lan.store.rows('works') if work['filename'] == name), None)
                if work and Path(work['local_path']).is_file():
                    continue
            if name in image_names:
                continue
            path = output_dir / name
            if path.suffix.lower() not in VIDEO_SUFFIXES or path.resolve().parent != output_dir.resolve() or not path.is_file():
                raise HTTPException(404, f"作品不存在或不可访问：{name}")
        store.set_many(names, rating)
        return {"items": [{"filename": name, "rating": rating} for name in names]}

    app.include_router(router)
