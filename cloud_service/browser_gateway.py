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
                   secure: bool = True) -> FastAPI:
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

    @app.middleware('http')
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers.update({
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
            'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data: https:; media-src https: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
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

    app.mount('/', StaticFiles(directory=assets), name='cloud-browser-assets')
    return app
