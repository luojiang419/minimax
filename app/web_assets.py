"""应用界面每次重验证资源，生成媒体继续沿用自身缓存策略。"""
from pathlib import PurePosixPath

from starlette.middleware.base import BaseHTTPMiddleware


class WorkbenchAssetCache(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        path = request.url.path
        application_path = path == '/' or path.startswith(('/assets/', '/clone-center/', '/image-studio/'))
        script_path = path.count('/') == 1 and path.endswith(('.js', '.css'))
        if (request.method in ('GET', 'HEAD') and (application_path or script_path)
                and (path == '/' or PurePosixPath(path).suffix in ('.html', '.js', '.css', '.json'))):
            response.headers['Cache-Control'] = 'no-cache, max-age=0, must-revalidate'
        return response
