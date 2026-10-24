"""独立云端用户网页与同源网关；业务数据只由权威云 API 写入。"""
from __future__ import annotations

from contextlib import asynccontextmanager
import asyncio
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx

MAX_BODY = 73 * 1024 * 1024
COOKIE = 'minimax_cloud_refresh'
PERSIST = 'minimax_cloud_persist'
# 独立入口仅向用户开放业务 API，不转发运营接口或任意目标。
ROUTES = {
    'GET': re.compile(r'^/(health|pricing|me|wallet(?:/entries)?|recharge-orders|jobs(?:/[\w-]+)?|payment-methods/(?:wechat|alipay)/qr|support/tickets(?:/[\w-]+/messages)?|support/messages/[\w-]+/image)$'),
    'POST': re.compile(r'^/(auth/(?:register|login|refresh|logout|password-reset/(?:start|complete))|recharge-orders(?:/[\w-]+/recheck)?|jobs(?:/quote|/[\w-]+/cancel)?|support/tickets(?:/[\w-]+/messages(?:-json)?)?)$'),
}


class UploadSlots:
    """大素材按请求串行转发，避免同时缓存多份 72 MiB 的生成 JSON。"""
    def __init__(self, app):
        self.app, self.lock = app, asyncio.Lock()

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and scope.get('method') == 'POST' and scope.get('path') in {'/api/jobs', '/api/jobs/quote'}:
            async with self.lock:
                return await self.app(scope, receive, send)
        return await self.app(scope, receive, send)


def create_gateway(*, upstream: str | None = None, origin: str | None = None,
                   transport: httpx.AsyncBaseTransport | None = None,
                   secure: bool = True, state_dir: Path | None = None,
                   assistant_transport: httpx.BaseTransport | None = None) -> FastAPI:
    upstream = (upstream or os.environ['CLOUD_PORTAL_UPSTREAM']).rstrip('/')
    origin = (origin or os.environ['CLOUD_PORTAL_ORIGIN']).rstrip('/')
    if secure and (not upstream.startswith('https://') or not origin.startswith('https://')):
        raise RuntimeError('云端网页生产入口及上游必须使用 HTTPS')
    assets = Path(__file__).with_name('browser_web')
    manifest = json.loads((assets / 'manifest.json').read_text(encoding='utf-8'))['sha256']
    for name, expected in manifest.items():
        if hashlib.sha256((assets / name).read_bytes()).hexdigest() != expected:
            raise RuntimeError('云端页面资源不一致，请运行 scripts/sync_cloud_browser.py')
    ca = os.getenv('CLOUD_PORTAL_CA')
    verify = ssl.create_default_context(cafile=ca) if ca else True
    client = httpx.AsyncClient(base_url=upstream, verify=verify, transport=transport,
                               timeout=httpx.Timeout(180, connect=15), trust_env=False,
                               follow_redirects=False, limits=httpx.Limits(max_connections=12))

    @asynccontextmanager
    async def lifespan(_app):
        yield
        await client.aclose()

    app = FastAPI(title='MiniMax Cloud Browser', docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)
    app.add_middleware(UploadSlots)
    from .browser_assistant import AssistantStore, PersonalAssistant
    store = AssistantStore(state_dir or Path(os.getenv('CLOUD_PORTAL_STATE_DIR', str(Path(__file__).resolve().parents[1] / 'data/cloud-browser'))))
    assistant = PersonalAssistant(store, transport=assistant_transport)
    assistant_slots = asyncio.Semaphore(2)
    app.state.portal_store = store

    async def owner(request: Request) -> str:
        if getattr(request.state, 'portal_owner', None):
            return request.state.portal_owner
        authorization = request.headers.get('authorization', '')
        if not authorization.startswith('Bearer '):
            raise HTTPException(401, '请先登录云端账号')
        try:
            result = await client.get('/me', headers={'Authorization': authorization})
        except httpx.HTTPError:
            raise HTTPException(503, '暂时无法核验账号，请稍后重试') from None
        if result.status_code != 200:
            raise HTTPException(401, '云端登录已失效，请重新登录')
        request.state.portal_owner = str(result.json()['id'])
        return request.state.portal_owner

    app.state.portal_origin = origin
    from .browser_materials import install_routes as install_material_routes
    install_material_routes(app, store, owner, client)

    @app.get('/portal/bootstrap')
    async def portal_bootstrap(request: Request):
        user_id = await owner(request)
        return {'providers': store.public(user_id), 'assistant': store.enabled(user_id),
                'state': {'cloudTasks': store.state(user_id, 'cloud-tasks'), 'upscales': store.state(user_id, 'upscales')},
                'preferences': store.state(user_id, 'preferences')}

    @app.post('/portal/command/{command}')
    async def portal_command(command: str, request: Request):
        if request.headers.get('origin') != origin:
            raise HTTPException(403, '请求来源不匹配')
        user_id = await owner(request)
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 24 * 1024 * 1024:
                raise HTTPException(413, '助手素材或状态超过容量限制')
        try:
            args = json.loads(raw or b'{}')
            if not isinstance(args, dict):
                raise ValueError('请求格式无效')
            if command == 'persist_workbench_state':
                store.state(user_id, args.get('kind'), args.get('data'), save=True)
                return {'ok': True}
            if command == 'upsert_workbench_task':
                store.upsert_task(user_id, args.get('kind'), args.get('task'))
                return {'ok': True}
            if command == 'hide_cloud_work':
                jobs = await client.get('/jobs', headers={'Authorization': request.headers['authorization']})
                if jobs.status_code != 200 or not any(row['id'] == args.get('id') for row in jobs.json()):
                    raise HTTPException(404, '作品不存在')
                hidden = set(store.state(user_id, 'hidden-works'))
                hidden.add(args['id'])
                store.state(user_id, 'hidden-works', sorted(hidden), save=True)
                return {'ok': True}
            async with assistant_slots:
                return await asyncio.to_thread(assistant.run, user_id, command, args)
        except (ValueError, KeyError, TypeError) as error:
            raise HTTPException(400, str(error)) from None

    @app.get('/api/status')
    async def workbench_status(request: Request):
        await owner(request)
        result = await client.get('/jobs', headers={'Authorization': request.headers['authorization']})
        if result.status_code != 200:
            raise HTTPException(503, '云端任务服务暂不可用')
        jobs = result.json()
        return {'ready': True, 'engine': 'platform_h3', 'works_count': sum(row['status'] == 'succeeded' for row in jobs),
                'queue': {'running_count': sum(row['status'] in {'running','submitting'} for row in jobs),
                          'queued_count': sum(row['status'] == 'queued' for row in jobs)}}

    @app.get('/api/resources')
    async def workbench_resources(request: Request):
        await owner(request)
        return {'gpu': [], 'memory': None, 'managed': False}

    @app.get('/api/assistant-settings')
    async def workbench_assistant(request: Request):
        return store.enabled(await owner(request))

    @app.get('/api/clone/config')
    async def clone_config(request: Request):
        await owner(request)
        resolutions = ['0.6MP 16:9 - 1024x576', '0.6MP 9:16 - 576x1024', '0.6MP 1:1 - 768x768',
                       '0.6MP 4:3 - 896x672', '0.6MP 3:4 - 672x896', '0.6MP 21:9 - 1176x504']
        return {'resolutions': resolutions, 'models': {}, 'depth_models': [], 'settings': {
            'depth_mode': 'professional', 'depth_model': 'small', 'reference_mode': 'prompt_video',
            'upscale': False, 'steps': 12, 'seed': '', 'resolution': resolutions[0]}}

    @app.get('/api/clone/tasks')
    async def clone_tasks(request: Request):
        await owner(request)
        # 云端生成任务由同一工作台的账号任务通道提供；这里没有本地深度推理任务。
        return {'items': [], 'paused': False}

    @app.get('/api/works/page')
    async def workbench_works(request: Request, offset: int = 0, limit: int = 24, query: str = '', order: str = 'desc', media_type: str = 'all'):
        user_id = await owner(request)
        if offset < 0 or not 1 <= limit <= 200 or order not in {'asc','desc'} or media_type not in {'all','video','image'}:
            raise HTTPException(422, '分页或过滤参数无效')
        result = await client.get('/jobs', headers={'Authorization': request.headers['authorization']})
        if result.status_code != 200:
            raise HTTPException(503, '暂时无法读取云端作品')
        from datetime import datetime
        hidden = set(store.state(user_id, 'hidden-works'))
        metadata = {row['id']: row for row in store.state(user_id, 'cloud-tasks') if isinstance(row, dict) and row.get('id')}
        works = []
        for job in result.json():
            if job['status'] != 'succeeded' or job['id'] in hidden or media_type == 'image':
                continue
            saved = metadata.get(job['id'], {})
            name = f"优云H3-{job['id']}.mp4"
            if query.casefold() not in (name+' '+str(saved.get('prompt',''))).casefold():
                continue
            works.append({**saved, 'id': job['id'], 'filename': name, 'output': job['result_url'] or '',
                          'localPath': '', 'cloud': True, 'provider': 'platform', 'ownerId': user_id, 'status': 'done',
                          'media_type': 'video', 'resolution': job['resolution'], 'ratio': job['ratio'], 'duration': job['duration'],
                          'created_at': datetime.fromisoformat(job['created_at']).timestamp(), 'prompt': saved.get('prompt','')})
        works.sort(key=lambda row: row['created_at'], reverse=order == 'desc')
        return {'items': works[offset:offset+limit], 'total': len(works), 'offset': offset, 'limit': limit}

    @app.middleware('http')
    async def headers(request, call_next):
        if request.url.path == '/portal/materials':
            # 在 multipart 解析／临时文件落盘前核验身份，拒绝匿名大文件上传。
            try:
                await owner(request)
                if request.method == 'POST' and request.headers.get('origin') != origin:
                    return JSONResponse({'detail': '请求来源不匹配'}, status_code=403)
            except HTTPException as error:
                return JSONResponse({'detail': error.detail}, status_code=error.status_code)
        response = await call_next(request)
        response.headers.update({
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
            'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'SAMEORIGIN',
            'Content-Security-Policy': "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data: https:; media-src 'self' https: blob: data:; connect-src 'self' blob: data:; worker-src 'self' blob:; frame-ancestors 'self'; base-uri 'self'; form-action 'self'",
        })
        return response

    @app.get('/healthz')
    def health():
        return {'ok': True, 'service': 'minimax-cloud-browser'}

    @app.api_route('/api/{path:path}', methods=['GET', 'POST'])
    async def proxy(path: str, request: Request):
        route = '/' + path
        if not ROUTES[request.method].fullmatch(route):
            raise HTTPException(404, '接口不存在')
        # Cookie 仅用于刷新／登出；所有写入仍校验浏览器来源，防止跨站登录和刷新。
        if request.method == 'POST' and request.headers.get('origin') != origin:
            raise HTTPException(403, '请求来源不匹配，请通过正式网页访问')
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_BODY:
                raise HTTPException(413, '素材请求超过容量限制')
        if route in {'/auth/refresh', '/auth/logout'}:
            token = request.cookies.get(COOKIE)
            if not token:
                raise HTTPException(401, '请先登录')
            body = json.dumps({'refresh_token': token}).encode()
        forwarded = {name: request.headers[name] for name in ('authorization', 'content-type', 'idempotency-key')
                     if name in request.headers}
        # 8788 只监听回环地址；本机 Nginx 覆盖该头，公网不能指定限流身份。
        address = request.client.host if request.client else ''
        if address in {'127.0.0.1', '::1'}:
            address = request.headers.get('x-forwarded-for', address)
        try:
            forwarded['X-Forwarded-For'] = str(ipaddress.ip_address(address))
        except ValueError:
            pass
        try:
            result = await client.request(request.method, route, params=request.query_params,
                                          content=bytes(body), headers=forwarded)
        except httpx.HTTPError:
            return JSONResponse({'detail': '云服务暂时无法连接；提交结果可能尚未返回，请保留页面并查看任务后再重试'}, status_code=502)
        is_auth = route in {'/auth/login', '/auth/refresh'}
        refresh = None
        if is_auth and result.is_success:
            data = result.json()
            refresh = data.pop('refresh_token', None)
            # 与共享平台接口兼容，真实刷新令牌始终不暴露给 JavaScript。
            data['refresh_token'] = 'cookie'
            response = JSONResponse(data, status_code=result.status_code)
        else:
            response = Response(result.content, status_code=result.status_code,
                                headers={'Content-Type': result.headers.get('content-type', 'application/json')})
        if refresh:
            preference = request.headers.get('x-auto-login')
            persistent = preference == '1' if preference in {'0', '1'} else request.cookies.get(PERSIST) == '1'
            for name, value in ((COOKIE, refresh), (PERSIST, '1' if persistent else '0')):
                response.set_cookie(name, value, max_age=30*86400 if persistent else None,
                                    path='/api/auth', secure=secure, httponly=True, samesite='strict')
        if (route == '/auth/logout' and result.is_success) or (route == '/auth/refresh' and result.status_code == 401):
            for name in (COOKIE, PERSIST):
                response.delete_cookie(name, path='/api/auth', secure=secure, httponly=True, samesite='strict')
        return response

    @app.get('/')
    def index():
        return FileResponse(assets / 'index.html')

    if (assets / 'studio').is_dir():
        app.mount('/assets', StaticFiles(directory=assets), name='cloud-workbench-assets')
        for folder in ('clone-center', 'image-studio'):
            app.mount('/'+folder, StaticFiles(directory=assets / folder, html=True), name='cloud-'+folder)
    app.mount('/', StaticFiles(directory=assets), name='cloud-browser-assets')
    return app
