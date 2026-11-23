"""图片 Web 页的内存会话；继续通过现有 API Key 校验与作品隔离。"""
import secrets
import time
from threading import Lock
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

COOKIE = 'minimax_image_session'
PATH = '/api/image-studio'
MAX_AGE = 8 * 60 * 60


class ImageBrowserSession:
    def __init__(self, keys):
        self.keys = keys
        self.sessions = {}
        self.lock = Lock()

    def check_origin(self, request):
        origin = request.headers.get('origin')
        if origin and (urlsplit(origin).netloc != request.headers.get('host') or urlsplit(origin).scheme != request.url.scheme):
            raise HTTPException(403, '请求来源不匹配')

    def login(self, request, response):
        self.check_origin(request)
        header = request.headers.get('authorization', '')
        if not header.lower().startswith('bearer '):
            raise HTTPException(401, '请输入 API Key')
        principal = self.keys.principal(request)
        value, now = secrets.token_urlsafe(32), time.monotonic()
        with self.lock:
            self.sessions = {key: item for key, item in self.sessions.items() if item[1] > now}
            if len(self.sessions) >= 256:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[value] = (header, now + MAX_AGE)
        response.set_cookie(COOKIE, value, max_age=MAX_AGE, path=PATH, httponly=True,
                            secure=request.url.scheme == 'https', samesite='strict')
        response.headers['Cache-Control'] = 'no-store'
        return {'authenticated': True, 'name': principal.name}

    def logout(self, request, response):
        self.check_origin(request)
        with self.lock:
            self.sessions.pop(request.cookies.get(COOKIE), None)
        response.delete_cookie(COOKIE, path=PATH)
        response.headers['Cache-Control'] = 'no-store'
        return {'authenticated': False}

    def principal(self, request: Request):
        cookie = request.cookies.get(COOKIE)
        if request.headers.get('authorization') or not cookie:
            return self.keys.principal(request)
        self.check_origin(request)
        with self.lock:
            stored = self.sessions.get(cookie)
        if not stored or stored[1] <= time.monotonic():
            raise HTTPException(401, '图片连接已过期，请重新输入 API Key')
        # 每次仍查询原密钥库；重置、停用或删除 Key 立即撤销会话权限。
        scope = dict(request.scope)
        scope['headers'] = [*request.scope['headers'], (b'authorization', stored[0].encode('latin-1'))]
        return self.keys.principal(Request(scope))
