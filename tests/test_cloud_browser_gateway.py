"""浏览器网关的真实账号、Cookie、幂等和隔离回归（临时 SQLite + 模拟算力）。"""
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
import httpx

from cloud_service.app import create_app
from cloud_service.browser_gateway import create_gateway
from cloud_service.config import Config
from cloud_service.db import Wallet
from cloud_service.worker import run_once
from tests.test_cloud_service import FakeUpstream


class BrowserGatewayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        config = Config(f'sqlite:///{root.as_posix()}/test.db', 'x'*48, '', 'mock', 10000,
                        root/'objects', False, (), '', '', 587, '', '', '')
        self.backend = create_app(config, FakeUpstream())
        gateway = create_gateway(upstream='https://cloud.test', origin='https://portal.test',
                                 transport=httpx.ASGITransport(app=self.backend), state_dir=root/'portal',
                                 assistant_transport=getattr(self, 'llm_transport', None))
        self.client = TestClient(gateway, base_url='https://portal.test')
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.backend.state.sessions.kw['bind'].dispose()
        self.tmp.cleanup()

    def post(self, path, **kwargs):
        return self.client.post('/api'+path, headers={'Origin':'https://portal.test', **kwargs.pop('headers', {})}, **kwargs)

    def account(self, name='浏览器测试'):
        self.post('/auth/register', json={'username':name, 'email':f'u{len(name)}@example.com', 'password':'demo215'}).raise_for_status()
        result = self.post('/auth/login', json={'username':name,'password':'demo215'})
        result.raise_for_status()
        return result

    def test_http_only_cookie_rotation_logout_and_no_password_storage(self):
        result = self.account()
        self.assertEqual(result.json()['refresh_token'], 'cookie')
        cookie = result.headers['set-cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertIn('Secure', cookie)
        self.assertIn('SameSite=strict', cookie)
        old = self.client.cookies.get('minimax_cloud_refresh')
        refreshed = self.post('/auth/refresh', json={'refresh_token':'not-trusted'})
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertNotEqual(old, self.client.cookies.get('minimax_cloud_refresh'))
        persistent = self.post('/auth/refresh', headers={'X-Auto-Login':'1'}, json={})
        self.assertIn('Max-Age=2592000', persistent.headers['set-cookie'])
        session_only = self.post('/auth/refresh', headers={'X-Auto-Login':'0'}, json={})
        self.assertNotIn('Max-Age=', session_only.headers['set-cookie'])
        auth = {'Authorization':'Bearer '+refreshed.json()['access_token']}
        self.assertEqual(self.client.get('/api/me', headers=auth).status_code, 200)
        self.post('/auth/logout', headers=auth, json={}).raise_for_status()
        self.assertIsNone(self.client.cookies.get('minimax_cloud_refresh'))
        self.assertEqual(self.post('/auth/refresh',json={}).status_code,401)

    def test_foreign_origin_admin_and_private_files_are_blocked(self):
        self.assertEqual(self.client.post('/api/auth/login',headers={'Origin':'https://evil.test'},json={}).status_code,403)
        self.assertEqual(self.client.post('/api/auth/login',json={}).status_code,403)
        for route in ('/api/admin/users','/api/admin/recharge-orders','/.env','/browser_gateway.py','/api/support/messages/a/image/extra'):
            self.assertEqual(self.client.get(route).status_code,404,route)
        self.assertEqual(self.client.get('/api/wallet').status_code,401)
        response = self.client.get('/')
        self.assertEqual(response.status_code,200)
        self.assertIn('window.MinimaxCloudPortal=true',response.text)
        self.assertEqual(response.headers['cache-control'],'no-store')

    def test_recharge_job_persistence_idempotency_and_account_isolation(self):
        data = self.account().json()
        auth = {'Authorization':'Bearer '+data['access_token']}
        order = self.post('/recharge-orders', headers={**auth,'Idempotency-Key':'portal-order'},json={'amount_yuan':9.9,'method':'wechat'})
        self.assertEqual(order.status_code,200,order.text)
        self.assertEqual(order.json()['status'],'preallocated')
        self.assertEqual(self.client.get('/api/wallet',headers=auth).json()['available'],500)
        user_id = data['user']['id']
        with self.backend.state.sessions() as db:
            db.get(Wallet,user_id).available=1000
            db.commit()
        payload={'model':'MiniMax-H3','content':[{'type':'text','text':'浏览器云端集成测试'}],
                 'resolution':'768P','ratio':'16:9','duration':6}
        self.assertEqual(self.post('/jobs/quote',headers=auth,json={'payload':payload}).json()['points'],120)
        options={'headers':{**auth,'Idempotency-Key':'portal-job'},'json':{'payload':payload}}
        first=self.post('/jobs',**options);first.raise_for_status()
        self.assertEqual(self.post('/jobs',**options).json()['id'],first.json()['id'])
        self.assertTrue(run_once(self.backend.state.sessions,self.backend.state.config.object_dir,self.backend.state.upstream))
        self.assertTrue(run_once(self.backend.state.sessions,self.backend.state.config.object_dir,self.backend.state.upstream))
        row=self.client.get('/api/jobs/'+first.json()['id'],headers=auth).json()
        self.assertEqual(row['status'],'succeeded')
        # 全新客户端／设备只需重新登录；作品不依赖浏览器缓存。
        again=self.post('/auth/login',json={'username':'浏览器测试','password':'demo215'}).json()
        self.assertEqual(len(self.client.get('/api/jobs',headers={'Authorization':'Bearer '+again['access_token']}).json()),1)
        other=self.account('另一个浏览器用户').json()
        other_auth={'Authorization':'Bearer '+other['access_token']}
        self.assertEqual(self.client.get('/api/jobs',headers=other_auth).json(),[])
        self.assertEqual(self.client.get('/api/jobs/'+row['id'],headers=other_auth).status_code,404)
        self.assertEqual(self.client.get('/api/recharge-orders',headers=other_auth).json(),[])

    def test_upstream_failure_is_not_retried(self):
        calls=[]
        async def fail(request):
            calls.append(request.url.path)
            raise httpx.ConnectError('fixture',request=request)
        gateway=create_gateway(upstream='https://offline.test',origin='https://portal.test',transport=httpx.MockTransport(fail),state_dir=Path(self.tmp.name)/'offline-portal')
        with TestClient(gateway,base_url='https://portal.test') as client:
            response=client.post('/api/jobs',headers={'Origin':'https://portal.test'},json={})
            self.assertEqual(response.status_code,502)
            self.assertEqual(calls,['/jobs'])


if __name__ == '__main__':
    unittest.main()
