"""模型源自动路由：魔塔直连，外部源复用用户设置及系统代理。"""
from __future__ import annotations

import json
import os
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import getproxies


def valid_partial_response(status, headers, start, size):
    """魔塔 Git 小文件可能用 200 返回 Range；只接受完整匹配的字节范围。"""
    if status not in {200, 206} or headers.get('Content-Range') != f'bytes {start}-{size-1}/{size}':
        return False
    length = headers.get('Content-Length')
    return length is None or length == str(size-start)


def user_proxy(settings):
    candidate = str(settings.get('proxy') or '').strip()
    if not candidate and os.environ.get('APPDATA'):
        path = Path(os.environ['APPDATA']) / 'MiniMax H3 Workbench/updates/settings.json'
        try:
            update = json.loads(path.read_text(encoding='utf-8'))
            if update.get('networkMode') == 'manualProxy':
                candidate = update.get('manualProxyUrl', '')
        except (OSError, ValueError):
            pass
    if not candidate:
        proxies = getproxies()
        candidate = proxies.get('https') or proxies.get('http') or proxies.get('all') or ''
    return candidate if urlsplit(candidate).scheme in {'http', 'https', 'socks5', 'socks5h'} else ''


def configure_session(session, settings, url):
    mode = settings.get('network', 'auto')
    host = (urlsplit(url).hostname or '').lower()
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == 'localhost'
    domestic = host == 'modelscope.cn' or host.endswith('.modelscope.cn')
    proxy = user_proxy(settings) if not local and (mode == 'proxy' or (mode == 'auto' and not domestic)) else ''
    session.trust_env = False
    session.proxies.clear()
    if proxy:
        session.proxies.update(http=proxy, https=proxy)
    return 'proxy' if proxy else 'direct'
