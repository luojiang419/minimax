"""云端克隆素材私有存储；只向上传者提供文件，不需要本地推理模型。"""
from __future__ import annotations

import hashlib
import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4
from urllib.parse import urlsplit

from fastapi import File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
import httpx


def install_routes(app, store, owner, cloud_client):
    clip_slots = asyncio.Semaphore(1)
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS portal_materials (user_id TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, path TEXT NOT NULL, PRIMARY KEY(user_id,id))')

    @app.post('/portal/materials')
    async def upload(request: Request, file: UploadFile = File(...), kind: str = Form(...)):
        if request.headers.get('origin') != app.state.portal_origin:
            raise HTTPException(403, '请求来源不匹配')
        user_id = await owner(request)
        allowed = {'image': {'image/png','image/jpeg','image/webp','image/gif'},
                   'video': {'video/mp4','video/webm','video/quicktime','video/x-matroska'}}
        if kind not in allowed or file.content_type not in allowed[kind]:
            raise HTTPException(422, '请选择有效的图片或视频素材')
        limit = (128 if kind == 'image' else 384) * 1024 * 1024
        folder = store.directory / 'materials' / hashlib.sha256(user_id.encode()).hexdigest()
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        identifier = 'desktop-cloud-'+str(uuid4())
        destination = folder / identifier
        size = 0
        try:
            with destination.open('xb') as output:
                while chunk := await file.read(1024*1024):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, '素材超过容量限制')
                    if shutil.disk_usage(folder).free < 1024*1024*1024:
                        raise HTTPException(507, '素材空间暂不足，请清理旧素材后重试')
                    output.write(chunk)
            if not size:
                raise HTTPException(422, '素材文件为空')
            with store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                personal = db.execute('SELECT COALESCE(SUM(size),0) FROM portal_materials WHERE user_id=?', (user_id,)).fetchone()[0]
                total = db.execute('SELECT COALESCE(SUM(size),0) FROM portal_materials').fetchone()[0]
                if personal+size > 2*1024**3 or total+size > 8*1024**3:
                    raise HTTPException(413, '已达到素材存储上限，请先清理旧素材')
                db.execute('INSERT INTO portal_materials VALUES(?,?,?,?,?,?,?)', (user_id, identifier, (file.filename or 'material')[:240], kind,
                           file.content_type, size, str(destination.relative_to(store.directory))))
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        finally:
            await file.close()
        return {'id': identifier, 'name': (file.filename or 'material')[:240], 'kind': kind, 'size': size}

    @app.get('/portal/materials/{identifier}')
    async def read(identifier: str, request: Request):
        user_id = await owner(request)
        with store.connect() as db:
            row = db.execute('SELECT name,kind,mime,path FROM portal_materials WHERE user_id=? AND id=?', (user_id,identifier)).fetchone()
        if not row:
            raise HTTPException(404, '素材不存在')
        path = (store.directory / row[3]).resolve()
        if not path.is_relative_to(store.directory.resolve()) or not path.is_file():
            raise HTTPException(404, '素材不可用')
        return FileResponse(path, media_type=row[2], filename=row[0], content_disposition_type='inline')

    @app.get('/portal/materials/{identifier}/clip')
    async def clip(identifier: str, request: Request, start: float, end: float):
        user_id = await owner(request)
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or not 2 <= end-start <= 15.01:
            raise HTTPException(422, '请选择 2–15 秒的视频区间')
        with store.connect() as db:
            row = db.execute('SELECT path FROM portal_materials WHERE user_id=? AND id=? AND kind="video"', (user_id,identifier)).fetchone()
        if not row:
            raise HTTPException(404, '视频素材不存在')
        source = (store.directory / row[0]).resolve()
        if not source.is_relative_to(store.directory.resolve()) or not source.is_file():
            raise HTTPException(404, '视频素材不可用')
        ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
        if not ffmpeg or not ffprobe:
            raise HTTPException(503, '云端视频裁切组件尚未就绪')
        async def run(*args, timeout=120):
            process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                stdout, _ = await asyncio.wait_for(process.communicate(), timeout)
            except BaseException:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
                raise
            if process.returncode:
                raise HTTPException(422, '视频无法读取或裁切，请检查视频格式与区间')
            return stdout
        async with clip_slots:
            probe = json.loads(await run(ffprobe,'-v','error','-show_entries','format=duration','-of','json',str(source),timeout=30))
            if end > float(probe.get('format',{}).get('duration',0))+.1:
                raise HTTPException(422, '选区超出源视频时长')
            temporary = tempfile.TemporaryDirectory(prefix='minimax-cloud-clip-')
            output = Path(temporary.name) / 'reference.mp4'
            try:
                await run(ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-ss',str(start),'-i',str(source),'-t',str(end-start),
                          '-map','0:v:0','-map','0:a?', '-vf',"scale='min(1280,iw)':-2",'-c:v','libx264','-preset','veryfast','-crf','20',
                          '-threads','1','-pix_fmt','yuv420p','-c:a','aac','-b:a','128k','-movflags','+faststart',str(output))
                if not output.is_file() or not 1000 < output.stat().st_size < 50*1024*1024:
                    raise HTTPException(422, '裁切结果无效或超过 50 MiB，请缩短区间')
            except BaseException:
                temporary.cleanup()
                raise
        return FileResponse(output, media_type='video/mp4', filename='reference.mp4', background=BackgroundTask(temporary.cleanup))

    @app.post('/portal/comparison')
    async def comparison(request: Request):
        if request.headers.get('origin') != app.state.portal_origin:
            raise HTTPException(403, '请求来源不匹配')
        user_id = await owner(request)
        raw = await request.body()
        if len(raw) > 8192:
            raise HTTPException(413, '对比请求过大')
        try:
            data = json.loads(raw)
            start, end = float(data['start']), float(data['end'])
            identifier, task_id = str(data['sourceId']), str(data['taskId'])
        except (ValueError, KeyError, TypeError):
            raise HTTPException(422, '对比参数无效') from None
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or not 2 <= end-start <= 15.01:
            raise HTTPException(422, '对比视频区间无效')
        with store.connect() as db:
            row = db.execute('SELECT path FROM portal_materials WHERE user_id=? AND id=? AND kind="video"', (user_id,identifier)).fetchone()
        if not row:
            raise HTTPException(404, '参考视频不存在')
        result = await cloud_client.get('/jobs', headers={'Authorization': request.headers['authorization']})
        jobs = result.json() if result.status_code == 200 else []
        job = next((item for item in jobs if item['id'] == task_id and item['status'] == 'succeeded'), None)
        if not job:
            raise HTTPException(404, '当前账号的成片不存在')
        refreshed = await cloud_client.get('/jobs/'+task_id, headers={'Authorization': request.headers['authorization']})
        url = (refreshed.json() if refreshed.status_code == 200 else job).get('result_url') or ''
        if urlsplit(url).scheme != 'https':
            raise HTTPException(422, '成片地址暂不可用')
        source = (store.directory / row[0]).resolve()
        if not source.is_relative_to(store.directory.resolve()) or not source.is_file():
            raise HTTPException(404, '参考视频不可用')
        ffmpeg = shutil.which('ffmpeg')
        if not ffmpeg:
            raise HTTPException(503, '视频对比组件尚未就绪')
        temporary = tempfile.TemporaryDirectory(prefix='minimax-cloud-compare-')
        target, output = Path(temporary.name)/'generated.mp4', Path(temporary.name)/'comparison.mp4'
        try:
            async with clip_slots:
                async with httpx.AsyncClient(timeout=120, follow_redirects=False, trust_env=False, transport=getattr(app.state,'portal_media_transport',None)) as media:
                    async with media.stream('GET',url) as response:
                        if response.status_code != 200:
                            raise HTTPException(502, '暂时无法读取成片，请刷新作品后重试')
                        size = 0
                        with target.open('xb') as file:
                            async for chunk in response.aiter_bytes(1024*1024):
                                size += len(chunk)
                                if size > 256*1024*1024 or shutil.disk_usage(temporary.name).free < 1024**3:
                                    raise HTTPException(413, '成片超过对比导出的容量限制')
                                file.write(chunk)
                panels='fps=24,scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2,setsar=1,setpts=PTS-STARTPTS'
                graph=f'[0:v]{panels},tpad=stop_mode=clone:stop_duration=30[left];[1:v]{panels}[right];[left][right]hstack=inputs=2:shortest=1,format=yuv420p[out]'
                process=await asyncio.create_subprocess_exec(ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-ss',str(start),'-i',str(source),'-i',str(target),
                    '-filter_complex_threads','1','-filter_complex',graph,'-map','[out]','-map','1:a?','-c:v','libx264','-threads','1','-preset','veryfast','-crf','20',
                    '-c:a','aac','-b:a','128k','-movflags','+faststart','-t',str(job['duration']),str(output),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                try:
                    await asyncio.wait_for(process.communicate(),150)
                except BaseException:
                    if process.returncode is None:
                        process.kill();await process.wait()
                    raise
                if process.returncode or not output.is_file():
                    raise HTTPException(422, '成片暂时无法合成对比视频')
        except BaseException:
            temporary.cleanup()
            raise
        return FileResponse(output, media_type='video/mp4', filename='clone-comparison.mp4', background=BackgroundTask(temporary.cleanup))
