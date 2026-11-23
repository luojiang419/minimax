"""突发请求超过线程／数据库容量时仍可完成，不得把全部线程阻塞在取连接上。"""
import asyncio
from pathlib import Path
import tempfile
import time
import unittest
import anyio
from fastapi import Depends, FastAPI
import httpx
from sqlalchemy import create_engine, text
from cloud_service.concurrency import RequestConcurrencyMiddleware


class RequestConcurrencyTest(unittest.TestCase):
    def test_burst_completes_with_small_real_connection_pool_and_health_stays_available(self):
        async def scenario(directory):
            engine = create_engine('sqlite:///'+(Path(directory)/'pool.db').as_posix(),
                pool_size=2,max_overflow=0,pool_timeout=0.1,connect_args={'check_same_thread':False})
            app=FastAPI()
            app.add_middleware(RequestConcurrencyMiddleware,limit=2)
            def db():
                with engine.connect() as connection:
                    connection.execute(text('select 1'))
                    yield connection
            @app.get('/read')
            def read(connection=Depends(db)):
                time.sleep(0.01)
                return {'value':connection.execute(text('select 1')).scalar()}
            @app.get('/health')
            async def health():
                return {'status':'ok'}
            anyio.to_thread.current_default_thread_limiter().total_tokens=4
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                    tasks=[asyncio.create_task(client.get('/read')) for _ in range(60)]
                    await asyncio.sleep(0.01)
                    start=time.monotonic()
                    self.assertEqual((await client.get('/health')).status_code,200)
                    self.assertLess(time.monotonic()-start,0.2)
                    responses=await asyncio.wait_for(asyncio.gather(*tasks),timeout=10)
                    self.assertTrue(all(r.status_code==200 and r.json()=={'value':1} for r in responses))
                self.assertEqual(engine.pool.checkedout(),0)
            finally:
                engine.dispose()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(scenario(directory))
