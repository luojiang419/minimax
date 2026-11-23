"""先在异步入口排队，再占用同步线程与数据库连接，防止连接池饥饿。"""
import asyncio


class RequestConcurrencyMiddleware:
    def __init__(self, app, limit: int = 6):
        self.app = app
        # 小于 PostgreSQL 连接池容量，也限制 64 MiB Argon2 的同时占用量。
        self.slots = asyncio.Semaphore(limit)

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope.get('path') == '/health':
            return await self.app(scope, receive, send)
        async with self.slots:
            # 包括响应及 yield 依赖清理；不能仅保护 call_next 返回响应之前的部分。
            await self.app(scope, receive, send)
