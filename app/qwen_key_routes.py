"""本机 Key 管理路由及旧 Qwen 端口上的原路径分发。"""
from __future__ import annotations

from pathlib import Path
import ipaddress
import os
import socket
import subprocess

import psutil

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from .config import ROOT_DIR
from .qwen_key_migration import migrate_legacy
from .qwen_keys import LEGACY_CONTROL_PORT, LEGACY_PUBLIC_PORT, check_management_request


class NewKey(BaseModel):
    name: str = Field(min_length=1, max_length=32)


class ImportKeys(BaseModel):
    path: str = ''


def windows_primary_ipv4():
    if os.name != 'nt':
        return None
    command = '''
    Get-NetIPConfiguration -Detailed |
        Where-Object { $_.NetAdapter.HardwareInterface -and $_.IPv4Address -and $_.IPv4DefaultGateway } |
        Sort-Object { $_.NetIPv4Interface.InterfaceMetric + $_.IPv4DefaultGateway[0].RouteMetric } |
        Select-Object -First 1 |
        ForEach-Object { $_.IPv4Address[0].IPAddress }
    '''
    try:
        return subprocess.check_output(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, timeout=8, text=True,
        ).strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def client_addresses():
    status = psutil.net_if_stats()
    addresses = []
    for name, rows in psutil.net_if_addrs().items():
        if name not in status or not status[name].isup:
            continue
        for row in rows:
            if row.family != socket.AF_INET:
                continue
            address = ipaddress.IPv4Address(row.address)
            if not (address.is_loopback or address.is_link_local or address.is_unspecified):
                addresses.append(row.address)

    primary = windows_primary_ipv4()
    if not primary:
        try:
            # UDP connect 只读取默认路由选出的本地地址。
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect(('192.0.2.1', 9))
                primary = probe.getsockname()[0]
        except OSError:
            pass
    ordered = [primary, *addresses] if primary in addresses else addresses
    return list(dict.fromkeys(ordered))


def install_key_routes(app, compat, studio):
    def management(request: Request, response: Response):
        check_management_request(request)
        response.headers['Cache-Control'] = 'no-store'

    router = APIRouter(dependencies=[Depends(management)])

    @router.get('')
    def keys():
        return {'keys': studio.keys.list()}

    @router.post('', status_code=201)
    def create(payload: NewKey):
        return studio.keys.create(payload.name)

    @router.get('/{key_id}/secret')
    def reveal(key_id: str):
        return {'api_key': studio.keys.reveal(key_id)}

    @router.post('/{key_id}/rotate')
    def rotate(key_id: str):
        return studio.keys.rotate(key_id)

    @router.post('/{key_id}/disable')
    def disable(key_id: str):
        return studio.keys.disable(key_id)

    @router.delete('/{key_id}', status_code=204)
    def delete(key_id: str):
        studio.keys.delete(key_id)
        return Response(status_code=204)

    app.include_router(router, prefix='/api/qwen/keys')
    compat.include_router(router, prefix='/api/keys')

    @app.get('/api/qwen/access', dependencies=[Depends(check_management_request)])
    def access(request: Request):
        addresses = client_addresses()
        public = next((item for item in studio.keys.listeners if item['port'] == LEGACY_PUBLIC_PORT and item['listening']), None)
        client_url = f'http://{addresses[0] if addresses else "127.0.0.1"}:{LEGACY_PUBLIC_PORT}' if public else str(request.base_url).rstrip('/') + '/qwen'
        host = addresses[0] if addresses else request.url.hostname
        # H3 使用主服务端口；8192/8193 的同名 /api/jobs 必须继续交给旧 Qwen。
        video_url = str(request.base_url.replace(hostname=host)).rstrip('/')
        return {'authentication_enabled': studio.keys.setting('authentication_enabled', False),
                'legacy_ports_enabled': studio.keys.setting('legacy_ports_enabled', False),
                'listeners': studio.keys.listeners, 'migration': studio.keys.setting('migration'),
                'migration_error': getattr(studio.keys, 'migration_error', None),
                'client_url': client_url, 'h3_url': video_url, 'lan_addresses': addresses,
                'lan_port': (request.scope.get('server') or (None, None))[1],
                'legacy_control_url': f'http://127.0.0.1:{LEGACY_CONTROL_PORT}',
                'legacy_public_port': LEGACY_PUBLIC_PORT}

    @app.post('/api/qwen/import', dependencies=[Depends(check_management_request)])
    def import_keys(payload: ImportKeys):
        path = Path(payload.path) if payload.path.strip() else ROOT_DIR.parent / 'qwen2.1/data/gallery.sqlite3'
        if path.is_dir():
            path = path / 'data/gallery.sqlite3' if (path / 'data/gallery.sqlite3').is_file() else path / 'gallery.sqlite3'
        try:
            return migrate_legacy(studio, path)
        except (ValueError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc

    # 外层先按旧端口分流到 Qwen，避免把旧 /api/jobs 误识别为视频请求。
    from .h3_key_auth import H3KeyAuth
    app.add_middleware(H3KeyAuth, keys=studio.keys)
    app.add_middleware(QwenLegacyPortMiddleware, compat=compat)


class QwenLegacyPortMiddleware:
    def __init__(self, app, compat):
        self.app, self.compat = app, compat

    async def __call__(self, scope, receive, send):
        port = (scope.get('server') or (None, None))[1]
        path = scope.get('path', '')
        legacy = port in {LEGACY_CONTROL_PORT, LEGACY_PUBLIC_PORT}
        if scope['type'] == 'http' and port == LEGACY_PUBLIC_PORT:
            relative = path.removeprefix('/qwen')
            if relative in {'/docs', '/redoc', '/openapi.json'} or relative.startswith(('/api/keys', '/api/console', '/api/accounts')):
                await JSONResponse({'detail': 'Not Found'}, status_code=404)(scope, receive, send)
                return
        if scope['type'] == 'http' and legacy and not path.startswith('/qwen/'):
            forwarded = dict(scope)
            forwarded['qwen_legacy'] = True
            await self.compat(forwarded, receive, send)
            return
        await self.app(scope, receive, send)
