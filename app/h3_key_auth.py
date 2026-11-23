"""H3 原生视频 API 复用图片服务的命名 Key 和本机访问规则。"""
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse


class H3KeyAuth:
    # 静态页面和浏览器媒体预览沿用工作台访问方式；API 下载走受保护的任务入口。
    paths = frozenset({
        '/api/generate', '/api/generate-upload', '/api/jobs', '/api/job-history',
        '/api/works', '/api/works/page', '/api/videos', '/api/job-stats',
    })
    prefixes = ('/api/jobs/', '/api/job-history/', '/api/works/')

    def __init__(self, app, keys):
        self.app, self.keys = app, keys

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '').rstrip('/')
        if (scope['type'] == 'http' and scope.get('method') != 'OPTIONS'
                and (path in self.paths or path.startswith(self.prefixes))
                and 'authorization' in Request(scope).headers):
            try:
                # 旧 H3 调用可不传 Key；显式传入时必须有效，不能静默忽略错误 Key。
                # 与 Qwen 共用校验、轮换、停用和计数；校验完成前不读取上传内容。
                await run_in_threadpool(self.keys.principal, Request(scope))
            except HTTPException as exc:
                await JSONResponse({'detail': exc.detail}, status_code=exc.status_code,
                                   headers=exc.headers)(scope, receive, send)
                return
        await self.app(scope, receive, send)
