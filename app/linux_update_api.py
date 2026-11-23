"""服务器更新管理接口与在途请求保护。"""
from __future__ import annotations

import os
import platform
import time
import uuid
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from .linux_updates import UpdateEngine, write_json
from .qwen_keys import check_management_request


def supported(root: Path):
    return platform.system()=='Linux' and (root/'deployment/linux_updater.py').is_file()


def install_routes(app,root: Path):
    engine=UpdateEngine(root)
    runtime_version=engine.current()

    @app.get('/api/server-updates/runtime')
    def runtime():
        if not supported(root):raise HTTPException(404,'Linux更新器未安装')
        return {'version':runtime_version,'platform':'linux_x86_64'}

    def manage(request):
        check_management_request(request)
        if not supported(root):raise HTTPException(404,'此主机未安装Linux独立更新器')
        if (root/'config/public-release.json').is_file():
            from .public_settings import is_owner
            if not is_owner(request,root):raise HTTPException(401,'请先使用实例管理码解锁设置')

    @app.get('/api/server-updates/status')
    def status(request: Request):
        manage(request)
        return {**engine.state(),'settings':engine.settings()}

    @app.post('/api/server-updates/check')
    def check(request: Request):
        manage(request)
        write_json(engine.folder/'request.json',{'action':'check','created_at':time.time()})
        return engine.status('queued','已请求检查Linux更新')

    @app.post('/api/server-updates/install')
    def install(request: Request):
        manage(request)
        write_json(engine.folder/'request.json',{'action':'install','created_at':time.time()})
        return engine.status('queued','更新请求已加入队列')

    @app.post('/api/server-updates/settings')
    def settings(payload: dict,request: Request):
        manage(request)
        if payload.get('policy') not in {'automatic','manual','disabled'}:raise HTTPException(400,'更新策略无效')
        write_json(root/'config/server-updates.json',{'policy':payload['policy'],'checkIntervalSeconds':21600})
        return engine.settings()

    @app.middleware('http')
    async def protect_requests(request,call_next):
        guarded=request.method=='POST' and (
            request.url.path.startswith(('/api/generate','/api/clone/','/v1/images/')) or request.url.path=='/api/image-studio/jobs')
        if not guarded or not supported(root):return await call_next(request)
        active=engine.folder/'active-requests'/f'{os.getpid()}-{uuid.uuid4().hex}.json'
        write_json(active,{'started_at':time.time(),'path':request.url.path})
        try:
            if (root/'config/server-update-maintenance.json').exists():
                return JSONResponse({'detail':'服务器正在更新，服务恢复后即可继续生成'},status_code=503,headers={'Retry-After':'10'})
            return await call_next(request)
        finally:active.unlink(missing_ok=True)
