"""在独立作品目录保存片场 MP4，供作品管理和视频参考共用。"""
from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile
import time
from uuid import uuid4

from fastapi import HTTPException, Query, Request
from fastapi.responses import FileResponse

MAX_BYTES = 100 * 1024**2
WORK_ID = re.compile(r'[0-9a-f]{32}')


def install_whitebox(router, store, directory: Path, owner):
    directory.mkdir(parents=True, exist_ok=True)
    with store.db() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS whitebox (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
            width INTEGER NOT NULL, height INTEGER NOT NULL, duration REAL NOT NULL, created REAL NOT NULL
        )''')
        db.execute("CREATE INDEX IF NOT EXISTS whitebox_owner ON whitebox(owner, created, id)")

    def media_path(work_id):
        return directory / (work_id + '.mp4')

    def item(row):
        return {'id': row['id'], 'filename': row['name'], 'media_type': 'whitebox',
                'output': '/api/ai-set/whitebox/' + row['id'] + '/media',
                'resolution': f"{row['width']}×{row['height']}", 'duration': row['duration'],
                'created_at': row['created'], 'mode': '白模参考'}

    def record(work_id, account):
        if not WORK_ID.fullmatch(work_id):
            raise HTTPException(404, '白模参考不存在')
        with store.db() as db:
            row = db.execute('SELECT * FROM whitebox WHERE owner=? AND id=?', (account, work_id)).fetchone()
        if row is None:
            raise HTTPException(404, '白模参考不存在')
        return row

    @router.post('/whitebox', status_code=201)
    async def save(request: Request, name: str = Query(max_length=320),
                   width: int = Query(ge=1, le=4096), height: int = Query(ge=1, le=4096),
                   duration: float = Query(gt=0, le=300)):
        account = await owner(request)
        if request.headers.get('content-type', '').split(';',1)[0] != 'video/mp4':
            raise HTTPException(415, '请上传 MP4 白模视频')
        name = re.sub(r'[\x00-\x1f\\/:*?"<>|]', '_', name).strip(' .')
        if name.lower().endswith('.mp4'):
            name = name[:-4]
        name = (name[:200] or '白模参考') + '.mp4'
        work_id = uuid4().hex
        target = media_path(work_id)
        fd, temp_name = tempfile.mkstemp(dir=directory, suffix='.upload')
        temp = Path(temp_name)
        try:
            head, size = bytearray(), 0
            with os.fdopen(fd, 'wb') as file:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise HTTPException(413, '白模视频超过 100 MB')
                    if len(head) < 12:
                        head.extend(chunk[:12-len(head)])
                    file.write(chunk)
            if size < 24 or head[4:8] != b'ftyp':
                raise HTTPException(422, '白模 MP4 文件无效')
            temp.replace(target)
            try:
                with store.db() as db:
                    db.execute('INSERT INTO whitebox VALUES(?,?,?,?,?,?,?)',
                               (work_id, account, name, width, height, duration, time.time()))
            except Exception:
                target.unlink(missing_ok=True)
                raise
        finally:
            temp.unlink(missing_ok=True)
        return item(record(work_id, account))

    @router.get('/whitebox')
    async def list_works(request: Request, offset: int = Query(0, ge=0), limit: int = Query(24, ge=1, le=200),
                         order: str = 'desc', query: str = Query('', max_length=200)):
        account = await owner(request)
        pattern = '%' + query.strip().lower().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        match = "owner=? AND (lower(name) LIKE ? ESCAPE '\\' OR id LIKE ? ESCAPE '\\')"
        args = (account, pattern, pattern)
        sort = 'ASC' if order == 'asc' else 'DESC'
        with store.db() as db:
            total = db.execute(f'SELECT count(*) FROM whitebox WHERE {match}', args).fetchone()[0]
            rows = db.execute(f'SELECT * FROM whitebox WHERE {match} ORDER BY created {sort}, id {sort} LIMIT ? OFFSET ?',
                              (*args, limit, offset)).fetchall()
        return {'items':[item(row) for row in rows], 'total':total, 'offset':offset, 'limit':limit}

    @router.get('/whitebox/{work_id}/media')
    async def media(work_id: str, request: Request, download: bool = False):
        row = record(work_id, await owner(request))
        path = media_path(work_id)
        if not path.is_file():
            raise HTTPException(404, '白模参考视频文件不存在')
        return FileResponse(path, media_type='video/mp4', filename=row['name'],
                            content_disposition_type='attachment' if download else 'inline',
                            headers={'Cache-Control':'private, no-store'})

    @router.delete('/whitebox/{work_id}')
    async def delete(work_id: str, request: Request):
        account = await owner(request)
        record(work_id, account)
        with store.db() as db:
            # 先获取写锁，避免并发删除时有两个请求操作同一文件。
            db.execute('BEGIN IMMEDIATE')
            media_path(work_id).unlink(missing_ok=True)
            db.execute('DELETE FROM whitebox WHERE id=? AND owner=?', (work_id, account))
        return {'ok':True}
