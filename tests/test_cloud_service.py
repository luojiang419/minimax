"""Cloud platform account, payment, generation and support integration checks."""
from io import BytesIO
import base64
import shutil
import subprocess
import httpx
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, inspect, text

from cloud_service.app import create_app
from cloud_service.config import Config
from cloud_service.db import Audit, PasswordReset, RechargeOrder, User, Wallet, WalletEntry, make_session_factory, utcnow
from cloud_service.security import hash_password
from cloud_service.upstream import Upstream
from cloud_service.worker import run_once
from cloud_service.submission_media import SubmissionRejected


class FakeUpstream(Upstream):
    def __init__(self):
        super().__init__("", "mock", 10000)

    def task(self, task_id):
        return {"task": {"id": task_id, "status": "succeeded", "resolution": "768P", "duration": 6,
                         "usage": {"total_seconds": 6}, "content": {"url": "https://example.com/video.mp4"}}}


class CloudServiceTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg'), 'needs FFmpeg')
    def test_mislabeled_audio_submission_and_billing_round_trip(self):
        source=Path(self.tmp.name)/'voice.m4a'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=1.2',
                        '-c:a','aac',str(source)],check=True,capture_output=True)
        audio='data:audio/mpeg;base64,'+base64.b64encode(source.read_bytes()).decode()
        self._gift(points=200)
        payload={'model':'MiniMax-H3','content':[{'type':'text','text':'参考音频测试'},
            {'type':'image_url','image_url':{'url':'https://example.com/person.png'},'role':'reference_image'},
            {'type':'audio_url','audio_url':{'url':audio},'role':'reference_audio'}],
            'resolution':'480P','ratio':'16:9','duration':5}
        created=self.client.post('/jobs',headers={**self.user,'Idempotency-Key':'mislabeled-audio'},json={'payload':payload})
        self.assertEqual(created.status_code,200,created.text)
        job=created.json()
        self.app.state.upstream=Upstream('test-secret','real',0)
        with patch('cloud_service.upstream.httpx.Client') as client:
            request=client.return_value.__enter__.return_value.request
            request.return_value=httpx.Response(200,json={'task_id':'fixture-audio-task'},
                request=httpx.Request('POST','https://example.test/video_generation'))
            self.assertTrue(run_once(self.app.state.sessions,self.app.state.config.object_dir,self.app.state.upstream))
            converted=request.call_args.kwargs['json']['content'][2]['audio_url']['url']
            self.assertNotEqual(converted,audio)
            self.assertTrue(base64.b64decode(converted.split(',',1)[1]).startswith(b'ID3'))
        self.app.state.upstream.task=lambda _id:{'task':{'id':_id,'status':'succeeded','resolution':'480P',
            'usage':{'total_seconds':5},'content':{'url':'https://example.com/audio-video.mp4'}}}
        self.assertTrue(run_once(self.app.state.sessions,self.app.state.config.object_dir,self.app.state.upstream))
        final=self.client.get(f"/jobs/{job['id']}",headers=self.user).json()
        self.assertEqual((final['status'],final['charged_points']),('succeeded',50))
        self.assertEqual(self.client.get('/wallet',headers=self.user).json(),{'available':150,'reserved':0})

    def test_definite_submission_rejection_releases_only_once(self):
        self._gift(points=200)
        payload={"model":"MiniMax-H3","content":[{"type":"text","text":"提交错误测试"}],"resolution":"480P","ratio":"16:9","duration":5}
        headers={**self.user,'Idempotency-Key':'submission-rejected'}
        job=self.client.post('/jobs',headers=headers,json={'payload':payload}).json()
        reason='优云智算 220：Params [Duration], should be in [1, 86400]'
        with patch.object(self.app.state.upstream,'submit',side_effect=SubmissionRejected(reason)) as submit:
            self.assertTrue(run_once(self.app.state.sessions,self.app.state.config.object_dir,self.app.state.upstream))
            submit.assert_called_once_with(payload,idempotency_key=f"cloud-job-{job['id']}")
        result=self.client.get(f"/jobs/{job['id']}",headers=self.user).json()
        self.assertEqual((result['status'],result['error'],result['charged_points']),('failed',reason,0))
        self.assertEqual(self.client.get('/wallet',headers=self.user).json(),{'available':200,'reserved':0})
        self.assertFalse(run_once(self.app.state.sessions,self.app.state.config.object_dir,self.app.state.upstream))
        self.assertEqual(self.client.post('/jobs',headers=headers,json={'payload':payload}).json()['id'],job['id'])
        with self.app.state.sessions() as session:
            self.assertEqual(session.query(WalletEntry).filter_by(kind='release',source_id=job['id']).count(),1)

    def test_missing_submission_receipt_stays_reserved(self):
        self._gift(points=200)
        payload={"model":"MiniMax-H3","content":[{"type":"text","text":"缺失回执测试"}],"resolution":"480P","ratio":"16:9","duration":5}
        job=self.client.post('/jobs',headers={**self.user,'Idempotency-Key':'submission-missing'},json={'payload':payload}).json()
        with patch.object(self.app.state.upstream,'submit',return_value={}):
            self.assertTrue(run_once(self.app.state.sessions,self.app.state.config.object_dir,self.app.state.upstream))
        result=self.client.get(f"/jobs/{job['id']}",headers=self.user).json()
        self.assertEqual(result['status'],'needs_review')
        self.assertEqual(self.client.get('/wallet',headers=self.user).json(),{'available':150,'reserved':50})

    def _check_blocked_failure(self, cancel):
        self._gift(points=200)
        payload={"model":"MiniMax-H3","content":[{"type":"text","text":"测试审核终态"}],"resolution":"480P","ratio":"16:9","duration":4}
        job=self.client.post('/jobs',headers={**self.user,'Idempotency-Key':'blocked-job'},json={'payload':payload}).json()
        factory=self.app.state.sessions
        self.assertTrue(run_once(factory,self.app.state.config.object_dir,self.app.state.upstream))
        calls=[]
        reason='未通过平台内容审查，原因：fixture moderation reason'
        def task(task_id):
            calls.append(task_id)
            return {'task':{'id':task_id,'status':'blocked','error':reason if cancel else {'code':'generation_failed','message':reason}}}
        self.app.state.upstream.task=task
        if cancel:
            self.client.post(f"/jobs/{job['id']}/cancel",headers=self.user).raise_for_status()
            self.app.state.upstream.cancel=lambda task_id: (_ for _ in ()).throw(RuntimeError('任务已结束，不能取消'))
        with patch('cloud_service.worker.log.exception'):
            self.assertTrue(run_once(factory,self.app.state.config.object_dir,self.app.state.upstream))
        result=self.client.get(f"/jobs/{job['id']}",headers=self.user).json()
        self.assertEqual((result['status'],result['error'],result['charged_points']),('failed',reason,0))
        self.assertEqual(len(calls),1)
        self.assertEqual(self.client.get('/wallet',headers=self.user).json(),{'available':200,'reserved':0})
        self.assertFalse(run_once(factory,self.app.state.config.object_dir,self.app.state.upstream))
        with factory() as session:
            releases=session.query(WalletEntry).filter_by(kind='release',source_id=job['id']).count()
            self.assertEqual(releases,1)

    def test_platform_eta_round_trip_missing_estimate_and_terminal(self):
        self._gift(points=200)
        payload={"model":"MiniMax-H3","content":[{"type":"text","text":"预计时间测试"}],"resolution":"480P","ratio":"16:9","duration":4}
        response=self.client.post('/jobs',headers={**self.user,'Idempotency-Key':'eta-task-001'},json={'payload':payload})
        self.assertEqual(response.status_code,200,response.text)
        job=response.json()
        self.assertIsNone(job['estimated_remaining_seconds'])
        factory=self.app.state.sessions
        self.assertTrue(run_once(factory,self.app.state.config.object_dir,self.app.state.upstream))
        state={'status':'running','estimated_remaining_seconds':120}
        self.app.state.upstream.task=lambda _id:{'task':dict(state)}
        self.assertTrue(run_once(factory,self.app.state.config.object_dir,self.app.state.upstream))
        result=self.client.get(f"/jobs/{job['id']}",headers=self.user).json()
        self.assertEqual(result['estimated_remaining_seconds'],120)
        self.assertTrue(result['eta_updated_at'].endswith('+00:00'))
        self.assertEqual(self.client.get('/jobs',headers=self.user).json()[0]['estimated_remaining_seconds'],120)
        self.assertEqual(self.client.get('/jobs',headers=self.admin).json(),[])
        state.pop('estimated_remaining_seconds')
        self.assertTrue(run_once(factory,self.app.state.config.object_dir,self.app.state.upstream))
        self.assertIsNone(self.client.get(f"/jobs/{job['id']}",headers=self.user).json()['estimated_remaining_seconds'])
        state.update(status='blocked',estimated_remaining_seconds=999,error='未通过审核')
        self.assertTrue(run_once(factory,self.app.state.config.object_dir,self.app.state.upstream))
        terminal=self.client.get(f"/jobs/{job['id']}",headers=self.user).json()
        self.assertEqual((terminal['status'],terminal['estimated_remaining_seconds']),('failed',0))
        self.assertEqual(terminal['charged_points'],0)

    def test_eta_schema_addition_is_idempotent_and_keeps_existing_records(self):
        engine=self.app.state.sessions.kw['bind']
        with engine.begin() as connection:
            connection.execute(text('ALTER TABLE cloud_platform_jobs DROP COLUMN estimated_remaining_seconds'))
            connection.execute(text('ALTER TABLE cloud_platform_jobs DROP COLUMN eta_updated_at'))
        for _ in range(2):
            factory=make_session_factory(str(engine.url))
            with factory() as session:
                self.assertIsNotNone(session.query(User).filter_by(name='测试用户').one_or_none())
            self.assertIn('estimated_remaining_seconds',{c['name'] for c in inspect(factory.kw['bind']).get_columns('cloud_platform_jobs')})
            factory.kw['bind'].dispose()

    def test_job_lists_are_always_scoped_to_authenticated_user(self):
        self._gift(points=200)
        payload={"model":"MiniMax-H3","content":[{"type":"text","text":"账号隔离测试"}],"resolution":"480P","ratio":"16:9","duration":4}
        first=self.client.post('/jobs',headers={**self.user,'Idempotency-Key':'scope-a-job'},json={'payload':payload})
        first.raise_for_status()
        member=self.client.post('/auth/register',json={'email':'scope-b@example.com','username':'隔离用户','password':'1234'}).json()['user']
        other=self._login('隔离用户','1234')
        self._gift(points=200,key='scope-b-gift',user_id=member['id'])
        second=self.client.post('/jobs',headers={**other,'Idempotency-Key':'scope-b-job'},json={'payload':payload})
        second.raise_for_status()
        self.assertEqual([row['id'] for row in self.client.get('/jobs',headers=self.user).json()],[first.json()['id']])
        for path in ['/jobs','/jobs?user_id=untrusted-other-user']:
            self.assertEqual([row['id'] for row in self.client.get(path,headers=other).json()],[second.json()['id']])
        self.assertEqual(self.client.get('/jobs',headers=self.admin).json(),[])
        self.assertEqual(self.client.get('/jobs').status_code,401)
        self.assertEqual(self.client.get(f"/jobs/{first.json()['id']}",headers=other).status_code,404)

    def test_blocked_upstream_releases_once_and_preserves_reason(self):
        self._check_blocked_failure(False)

    def test_cancel_error_still_queries_blocked_terminal_status(self):
        self._check_blocked_failure(True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        config = Config(f"sqlite:///{(root / 'test.db').as_posix()}", "x" * 48, "", "mock", 10000,
                        root / "objects", False, ("http://testserver",), "", "", 587, "", "", "")
        self.app = create_app(config, FakeUpstream())
        self.client = TestClient(self.app)
        with self.app.state.sessions() as db:
            admin_id = str(uuid4())
            db.add(User(id=admin_id, email="admin@example.com", name="运营", password_hash=hash_password("admin-password-123"), role="admin"))
            db.add(Wallet(user_id=admin_id, available=0, reserved=0))
            db.commit()
        self.admin = self._login("运营", "admin-password-123")
        registered = self.client.post("/auth/register", json={"email": "user@example.com", "username": "测试用户", "password": "1234"})
        self.assertEqual(registered.status_code, 200, registered.text)
        self.user = self._login("测试用户", "1234")

    def tearDown(self):
        self.client.close()
        self.app.state.sessions.kw["bind"].dispose()
        self.tmp.cleanup()

    def _login(self, username, password):
        res = self.client.post("/auth/login", json={"username": username, "password": password})
        self.assertEqual(res.status_code, 200, res.text)
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def _gift(self, points=101, reason="活动奖励", key="gift-request-001", user_id=None, auth=None):
        user_id = user_id or self.client.get("/me", headers=self.user).json()["id"]
        return self.client.post(f"/admin/users/{user_id}/gift-points",
                                headers={**(auth or self.admin), "Idempotency-Key": key},
                                json={"points": points, "reason": reason})

    def test_admin_users_search_pagination_and_private_data(self):
        for index in range(5):
            self.client.post("/auth/register", json={"email": f"member{index}@example.com",
                             "username": f"member{index}", "password": "1234"}).raise_for_status()
        rows = self.client.get("/admin/users?limit=4", headers=self.admin).json()
        self.assertEqual((rows["total"], len(rows["items"])), (6, 4))
        second = self.client.get("/admin/users?offset=4&limit=4", headers=self.admin).json()
        self.assertEqual(len(second["items"]), 2)
        self.assertEqual(len({u['id'] for u in rows['items'] + second['items']}), 6)
        self.assertTrue(all(u['role'] == 'user' for u in rows['items']))
        filtered = self.client.get("/admin/users", params={"q": "USER@EXAMPLE.COM"}, headers=self.admin).json()
        self.assertEqual(filtered['total'], 1)
        self.assertEqual(filtered['items'][0]['name'], '测试用户')
        self.assertEqual(filtered['items'][0]['available'], 0)
        self.assertIn('created_at', filtered['items'][0])
        self.assertNotIn('password_hash', filtered['items'][0])
        self.assertEqual(self.client.get('/admin/users', params={'q': '%'}, headers=self.admin).json()['total'], 0)
        self.assertEqual(self.client.get('/admin/users', headers=self.user).status_code, 403)
        self.assertEqual(self.client.get('/admin/users').status_code, 401)
        self.assertEqual(self.client.get('/admin/users?offset=-1', headers=self.admin).status_code, 422)

    def test_gift_points_ledger_pool_and_retry(self):
        before = self.client.get('/admin/overview', headers=self.admin).json()['allocatable_user_points']
        gifted = self._gift()
        self.assertEqual(gifted.status_code, 200, gifted.text)
        self.assertEqual(self._gift().json()['id'], gifted.json()['id'])
        self.assertEqual(self.client.get('/wallet', headers=self.user).json(), {'available': 101, 'reserved': 0})
        self.assertEqual(self.client.get('/admin/overview', headers=self.admin).json()['allocatable_user_points'], before - 101)
        for change in ({'points': 102}, {'reason': '另一次奖励'}):
            self.assertEqual(self._gift(**change).status_code, 409)
        other = self.client.post('/auth/register', json={'email': 'other@example.com', 'username': '其他用户', 'password': '1234'}).json()
        self.assertEqual(self._gift(user_id=other['user']['id']).status_code, 409)
        user_id = gifted.json()['user_id']
        rows = self.client.get(f'/admin/users/{user_id}/wallet-entries', headers=self.admin).json()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['kind'], rows[0]['reason'], rows[0]['operator_name']), ('gift', '活动奖励', '运营'))
        self.assertEqual(self.client.get('/wallet/entries', headers=self.user).json()[0]['available_delta'], 101)
        with self.app.state.sessions() as db:
            self.assertEqual(db.query(Audit).filter_by(action='gift_points').count(), 1)
            self.assertEqual(db.query(WalletEntry).filter_by(kind='gift').count(), 1)
        # 成功重试无需重新依赖上游余额服务。
        with patch.object(self.app.state.upstream, 'balance', side_effect=RuntimeError('offline')):
            self.assertEqual(self._gift().status_code, 200)

    def test_gift_points_pool_shortage_and_failure_do_not_issue_credits(self):
        self._gift(points=19999).raise_for_status()
        self.assertEqual(self._gift(points=2, key='gift-request-002').status_code, 409)
        self._gift(points=1, key='gift-request-002').raise_for_status()
        self.assertEqual(self.client.get('/admin/overview', headers=self.admin).json()['allocatable_user_points'], 0)
        self.assertEqual(self._gift(points=1, key='gift-request-003').status_code, 409)
        with patch.object(self.app.state.upstream, 'balance', side_effect=RuntimeError('offline')):
            self.assertEqual(self._gift(points=1, key='gift-request-004').status_code, 503)
        self.assertEqual(self.client.get('/wallet', headers=self.user).json()['available'], 20000)
        with self.app.state.sessions() as db:
            self.assertEqual(db.query(Audit).filter_by(action='gift_points').count(), 2)

    def test_user_gift_history_filters_before_limit_and_is_account_scoped(self):
        gifted = self._gift().json()
        user_id = gifted['user_id']
        with self.app.state.sessions() as db:
            for _ in range(101):
                db.add(WalletEntry(id=str(uuid4()), user_id=user_id, kind='settle', source_id=str(uuid4()),
                                   available_delta=0, reserved_delta=0, created_at=utcnow()+timedelta(seconds=1)))
            db.commit()
        self.assertEqual(len(self.client.get('/wallet/entries', headers=self.user).json()), 100)
        entries = self.client.get('/wallet/entries?kind=gift', headers=self.user).json()
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0]['source_id'], entries[0]['available_delta']), (gifted['id'], 101))
        self.assertNotIn('admin_id', entries[0])
        self.assertNotIn('reason', entries[0])
        self.client.post('/auth/register', json={'email':'another@example.com','username':'其他用户','password':'1234'}).raise_for_status()
        other = self._login('其他用户', '1234')
        self.assertEqual(self.client.get('/wallet/entries?kind=gift', headers=other).json(), [])
        self.assertEqual(self.client.get('/wallet/entries?kind=gift').status_code, 401)

    def _manual_recharge(self, amount=10, reference='WX-MANUAL-001', key='manual-request-001', user_id=None, **extra):
        user_id=user_id or self.client.get('/me', headers=self.user).json()['id']
        return self.client.post(f'/admin/users/{user_id}/recharge', headers={**self.admin,'Idempotency-Key':key},
                                json={'amount_yuan':amount,'method':'wechat','payment_reference':reference,**extra})

    def test_manual_recharge_without_user_declaration_is_paid_recharge_and_idempotent(self):
        response=self._manual_recharge()
        self.assertEqual(response.status_code,200,response.text)
        order=response.json()
        self.assertEqual((order['status'],order['amount_cents'],order['points']),('confirmed',1000,500))
        self.assertEqual(self._manual_recharge().json()['id'],order['id'])
        self.assertEqual(self._manual_recharge(key='manual-request-002').json()['id'],order['id'])
        self.assertEqual(self._manual_recharge(amount=11).status_code,409)
        self.assertEqual(self._manual_recharge(reference='WX-MANUAL-OTHER').status_code,409)
        self.assertEqual(self.client.get('/wallet',headers=self.user).json()['available'],500)
        self.assertEqual(self.client.get('/wallet/entries?kind=gift',headers=self.user).json(),[])
        self.assertEqual(self.client.get('/wallet/entries',headers=self.user).json()[0]['kind'],'recharge')
        self.assertEqual(len(self.client.get('/recharge-orders',headers=self.user).json()),1)
        with self.app.state.sessions() as db:
            self.assertEqual(db.query(Audit).filter_by(action='manual_recharge').count(),1)
        history=self.client.get(f"/admin/users/{order['user_id']}/wallet-entries",headers=self.admin).json()
        self.assertEqual((history[0]['operator_name'],history[0]['reason']),('运营','人工核实收款补录'))

    def test_manual_recharge_reuses_existing_order_and_blocks_ambiguous_matching(self):
        def create(key):
            return self.client.post('/recharge-orders',headers={**self.user,'Idempotency-Key':key},
                                    json={'amount_yuan':10,'method':'wechat'}).json()
        order=create('manual-pending-01')
        self.assertEqual(self._manual_recharge().json()['id'],order['id'])
        self.assertEqual(self.client.post(f"/admin/recharge-orders/{order['id']}/confirm",headers=self.admin,
                         json={'payment_reference':'WX-MANUAL-001'}).status_code,200)
        self.assertEqual(self.client.get('/wallet',headers=self.user).json()['available'],500)
        # 历史版本允许多笔未发分申报，迁移后仍须拒绝模糊匹配。
        first,second={'id':str(uuid4())},{'id':str(uuid4())}
        user_id=self.client.get('/me',headers=self.user).json()['id']
        with self.app.state.sessions() as db:
            for item in (first,second):
                db.add(RechargeOrder(id=item['id'],user_id=user_id,request_key=item['id'],amount_cents=1000,
                                     points=500,method='wechat',status='pending_review'))
            db.commit()
        self.assertEqual(self._manual_recharge(reference='WX-MANUAL-002',key='manual-request-002').status_code,409)
        chosen=self._manual_recharge(reference='WX-MANUAL-002',key='manual-request-002',order_id=second['id'])
        self.assertEqual(chosen.status_code,200,chosen.text)
        self.assertEqual(chosen.json()['id'],second['id'])
        self.assertEqual(self.client.get('/wallet',headers=self.user).json()['available'],1000)
        self.assertEqual(len(self.client.get('/admin/overview',headers=self.admin).json()['pending_orders']),1)
        self.assertNotEqual(first['id'],chosen.json()['id'])

    def test_manual_recharge_checks_permissions_reference_pricing_and_pool(self):
        user_id=self.client.get('/me',headers=self.user).json()['id']
        path=f'/admin/users/{user_id}/recharge'
        payload={'amount_yuan':10,'method':'wechat','payment_reference':'WX-MANUAL-001'}
        self.assertEqual(self.client.post(path,headers={**self.user,'Idempotency-Key':'manual-denied'},json=payload).status_code,403)
        for change in ({'amount_yuan':0},{'amount_yuan':9.91},{'method':'cash'},{'payment_reference':'      '}):
            self.assertEqual(self.client.post(path,headers={**self.admin,'Idempotency-Key':'manual-invalid'},json={**payload,**change}).status_code,422)
        with patch.object(self.app.state.upstream,'balance',return_value={'available_points':1,'total_points':1}):
            self.assertEqual(self._manual_recharge().status_code,409)
        with patch.object(self.app.state.upstream,'balance',side_effect=RuntimeError('offline')):
            self.assertEqual(self._manual_recharge().status_code,503)
        self.assertEqual(self.client.get('/wallet',headers=self.user).json()['available'],0)
        self.assertEqual(self.client.get('/recharge-orders',headers=self.user).json(),[])
        object.__setattr__(self.app.state.config,'max_recharge_yuan',1)
        self.assertEqual(self._manual_recharge().status_code,422)
        object.__setattr__(self.app.state.config,'max_recharge_yuan',3419)
        self._manual_recharge(amount=9.90).raise_for_status()
        self.assertEqual(self.client.get('/wallet',headers=self.user).json()['available'],500)
        other=self.client.post('/auth/register',json={'email':'other-paid@example.com','username':'其他用户','password':'1234'}).json()['user']
        self.assertEqual(self._manual_recharge(amount=9.90,key='manual-request-002',user_id=other['id']).status_code,409)

    def test_gift_points_permissions_validation_and_account_status(self):
        user_id = self.client.get('/me', headers=self.user).json()['id']
        self.assertEqual(self._gift(auth=self.user).status_code, 403)
        self.assertEqual(self.client.get(f'/admin/users/{user_id}/wallet-entries', headers=self.user).status_code, 403)
        for points in (0, -1, 1.5, True, '10', 2147483648):
            self.assertEqual(self._gift(points=points).status_code, 422)
        for reason in ('', ' ', '  '):
            self.assertEqual(self._gift(reason=reason).status_code, 422)
        self.assertEqual(self._gift(user_id=str(uuid4())).status_code, 404)
        admin_id = self.client.get('/me', headers=self.admin).json()['id']
        self.assertEqual(self._gift(user_id=admin_id).status_code, 404)
        with self.app.state.sessions() as db:
            db.get(User, user_id).active = False
            db.commit()
        self.assertEqual(self._gift(user_id=user_id).status_code, 409)
        self.assertEqual(self.client.get('/admin/users', headers=self.admin).json()['items'][0]['active'], False)
        with self.app.state.sessions() as db:
            self.assertEqual(db.get(Wallet, user_id).available, 0)
            self.assertEqual(db.query(Audit).count(), 0)

    def test_gift_respects_reserved_pool_and_recharge_coverage(self):
        user_id = self.client.get('/me', headers=self.user).json()['id']
        with self.app.state.sessions() as db:
            wallet = db.get(Wallet, user_id)
            wallet.available, wallet.reserved = 0, 100
            db.commit()
        with patch.object(self.app.state.upstream, 'balance', return_value={'available_points': 100, 'total_points': 100}) as balance:
            self.assertEqual(self._gift(points=101).status_code, 409)
            self._gift(points=100).raise_for_status()
            balance.assert_called_with(fresh=True)
            order = self.client.post('/recharge-orders', headers={**self.user, 'Idempotency-Key': 'gift-recharge-01'},
                                     json={'amount_yuan': 1, 'method': 'wechat'})
            self.assertEqual(order.status_code, 409)
            self.assertEqual(self.client.get('/wallet',headers=self.user).json(),{'available':100,'reserved':100})

    def test_recharge_cap_limits_new_orders_before_real_payment_review(self):
        object.__setattr__(self.app.state.config, "max_recharge_yuan", 1)
        self.assertEqual(self.client.get("/pricing").json()["max_recharge_yuan"], 1)
        blocked = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": "limited-order-2"},
                                   json={"amount_yuan": 2, "method": "wechat"})
        self.assertEqual(blocked.status_code, 422)
        allowed = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": "limited-order-1"},
                                   json={"amount_yuan": 1, "method": "wechat"})
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.json()["points"], 50)
        self.assertEqual(self.client.get("/wallet", headers=self.user).json(), {"available": 50, "reserved": 0})

    def test_recharge_packages_use_exact_cents_and_points(self):
        object.__setattr__(self.app.state.config, "max_recharge_yuan", 3419)
        packages = self.client.get("/pricing").json()["recharge_packages"]
        self.assertEqual([(item["amount_cents"], item["points"]) for item in packages],
                         [(990, 500), (1880, 1100), (7410, 4500), (18810, 12000), (37810, 25000),
                          (151810, 105000), (341810, 238000)])
        self.app.state.upstream.mock_points = 200000
        for index, package in enumerate(packages):
            key = f"recharge-package-{index}"
            response = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": key},
                                        json={"amount_yuan": package["amount_yuan"], "method": "alipay"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["amount_cents"], package["amount_cents"])
            self.assertEqual(response.json()["points"], package["points"])
            duplicate = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": key},
                                         json={"amount_yuan": package["amount_yuan"], "method": "alipay"})
            self.assertEqual(duplicate.json()["id"], response.json()["id"])
            self.assertEqual(self.client.get("/wallet",headers=self.user).json()["available"],package["points"])
            self.client.post(f"/admin/recharge-orders/{response.json()['id']}/mark-unpaid",headers=self.admin).raise_for_status()
        self.assertEqual(self.client.get("/wallet", headers=self.user).json(), {"available": 0, "reserved": 0})
        oversized = self.client.post(f"/admin/recharge-orders/{response.json()['id']}/confirm", headers=self.admin,
                                     json={"payment_reference": "ALIPAY-POOL-CHECK-001"})
        self.assertEqual(oversized.status_code, 409)
        self.assertEqual(self.client.get("/wallet", headers=self.user).json(), {"available": 0, "reserved": 0})
        for amount in (18.81, 18.805, 501):
            invalid = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": f"invalid-{amount}"},
                                       json={"amount_yuan": amount, "method": "wechat"})
            self.assertEqual(invalid.status_code, 422)

    def test_payment_job_downgrade_and_support(self):
        order = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": "recharge-001"},
                                 json={"amount_yuan": 10, "method": "wechat"})
        self.assertEqual(order.status_code, 200, order.text)
        order_id = order.json()["id"]
        duplicate = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": "recharge-001"},
                                     json={"amount_yuan": 10, "method": "wechat"})
        self.assertEqual(duplicate.json()["id"], order_id)
        self.assertEqual(self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": "recharge-001"},
                                          json={"amount_yuan": 20, "method": "wechat"}).status_code, 409)
        self.assertEqual(self.client.get("/wallet", headers=self.user).json()["available"], 500)
        self.assertEqual(len(self.client.get("/admin/overview", headers=self.admin).json()["pending_orders"]), 1)
        confirm = self.client.post(f"/admin/recharge-orders/{order_id}/confirm", headers=self.admin,
                                   json={"payment_reference": "WX-REAL-0001"})
        self.assertEqual(confirm.status_code, 200, confirm.text)
        self.assertEqual(self.client.get("/wallet", headers=self.user).json()["available"], 500)
        self.assertEqual(self.client.post(f"/admin/recharge-orders/{order_id}/confirm", headers=self.admin,
                                          json={"payment_reference": "WX-REAL-0001"}).status_code, 200)
        self.assertEqual(self.client.post(f"/admin/recharge-orders/{order_id}/confirm", headers=self.admin,
                                          json={"payment_reference": "WX-OTHER-0001"}).status_code, 409)
        self.assertEqual(self.client.get("/wallet", headers=self.user).json()["available"], 500)
        payload = {"model": "MiniMax-H3", "content": [{"type": "text", "text": "测试视频"}],
                   "resolution": "1080P", "ratio": "16:9", "duration": 6}
        quote = self.client.post("/jobs/quote", headers=self.user, json={"payload": payload})
        self.assertEqual(quote.json()["points"], 228)
        job = self.client.post("/jobs", headers={**self.user, "Idempotency-Key": "generate-001"}, json={"payload": payload})
        self.assertEqual(job.status_code, 200, job.text)
        changed = {**payload, "duration": 7}
        self.assertEqual(self.client.post("/jobs", headers={**self.user, "Idempotency-Key": "generate-001"},
                                          json={"payload": changed}).status_code, 409)
        self.assertEqual(self.client.get("/wallet", headers=self.user).json(), {"available": 272, "reserved": 228})
        self.assertTrue(run_once(self.app.state.sessions, self.app.state.config.object_dir, self.app.state.upstream))
        self.assertTrue(run_once(self.app.state.sessions, self.app.state.config.object_dir, self.app.state.upstream))
        settled = self.client.get(f"/jobs/{job.json()['id']}", headers=self.user).json()
        self.assertEqual((settled["status"], settled["resolution"], settled["charged_points"]), ("succeeded", "768P", 120))
        self.assertEqual(settled['result_url'], 'https://example.com/video.mp4')
        self.assertFalse((self.app.state.config.object_dir / 'videos').exists())
        self.app.state.upstream.task = lambda task_id: {'task': {'id': task_id, 'status': 'succeeded',
            'content': {'url': 'https://example.com/fresh-video.mp4'}}}
        refreshed = self.client.get(f"/jobs/{job.json()['id']}", headers=self.user).json()
        self.assertEqual(refreshed['result_url'], 'https://example.com/fresh-video.mp4')
        self.assertEqual(self.client.get(f"/jobs/{job.json()['id']}").status_code, 401)
        other = self.client.post('/auth/register', json={'email': 'other@example.com', 'username': '其他用户', 'password': '1234'})
        self.assertEqual(other.status_code, 200)
        other_auth = self._login('其他用户', '1234')
        self.assertEqual(self.client.get(f"/jobs/{job.json()['id']}", headers=other_auth).status_code, 404)
        self.assertEqual(self.client.get("/wallet", headers=self.user).json(), {"available": 380, "reserved": 0})
        ticket = self.client.post("/support/tickets", headers=self.user, json={"subject": "生成故障"}).json()
        img = BytesIO()
        Image.new("RGB", (8, 8), "red").save(img, format="PNG")
        sent = self.client.post(f"/support/tickets/{ticket['id']}/messages", headers=self.user,
                                data={"text": "请看截图"}, files={"image": ("error.png", img.getvalue(), "image/png")})
        self.assertEqual(sent.status_code, 200, sent.text)
        self.assertTrue(sent.json()["has_image"])
        encoded = base64.b64encode(img.getvalue()).decode()
        json_message = self.client.post(f"/support/tickets/{ticket['id']}/messages-json", headers=self.user,
                                        json={"text": "另一张截图", "image_data_url": f"data:image/png;base64,{encoded}"})
        self.assertEqual(json_message.status_code, 200, json_message.text)
        reply = self.client.post(f"/support/tickets/{ticket['id']}/messages", headers=self.admin, data={"text": "已经收到"})
        self.assertEqual(reply.status_code, 200, reply.text)
        messages = self.client.get(f"/support/tickets/{ticket['id']}/messages", headers=self.user).json()
        self.assertEqual(len(messages), 3)
        image = self.client.get(f"/support/messages/{sent.json()['id']}/image", headers=self.admin)
        self.assertEqual(image.status_code, 200)

    def test_unpaid_recheck_and_authorization(self):
        order = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": "recharge-002"},
                                 json={"amount_yuan": 10, "method": "alipay"}).json()
        self.assertEqual(self.client.post(f"/admin/recharge-orders/{order['id']}/mark-unpaid", headers=self.user).status_code, 403)
        self.assertEqual(self.client.post(f"/admin/recharge-orders/{order['id']}/mark-unpaid", headers=self.admin).json()["status"], "unpaid")
        self.assertEqual(self.client.post(f"/admin/recharge-orders/{order['id']}/confirm", headers=self.admin,
                                          json={"payment_reference": "ALI-REAL-0002"}).status_code, 409)
        self.assertEqual(self.client.post(f"/recharge-orders/{order['id']}/recheck", headers=self.user).json()["status"], "pending_review")
        self.assertEqual(self.client.post(f"/admin/recharge-orders/{order['id']}/confirm", headers=self.admin,
                                          json={"payment_reference": "ALI-REAL-0002"}).status_code, 200)

    def test_manual_password_reset_requires_admin_review_and_revokes_sessions(self):
        wrong = self.client.post("/auth/password-reset/start", json={"username": "测试用户", "email": "other@example.com"})
        self.assertEqual(wrong.status_code, 200)
        self.assertEqual(self.client.get('/admin/password-resets', headers=self.admin).json(), [])
        started = self.client.post("/auth/password-reset/start", json={"username": "测试用户", "email": "user@example.com"})
        self.assertEqual(started.status_code, 200, started.text)
        self.assertNotIn("dev_code", started.json())
        pending = self.client.get('/admin/password-resets', headers=self.admin).json()
        self.assertEqual(len(pending), 1)
        self.assertEqual(self.client.get('/admin/password-resets', headers=self.user).status_code, 403)
        self.assertEqual(self.client.post('/auth/password-reset/complete', json={"username": "测试用户", "email": "user@example.com", "code": "000000", "new_password": "5678"}).status_code, 400)
        self.assertEqual(self.client.post(f"/admin/password-resets/{pending[0]['user_id']}/approve", headers=self.user,
                                          json={'evidence': '已人工核验身份'}).status_code, 403)
        approved = self.client.post(f"/admin/password-resets/{pending[0]['user_id']}/approve", headers=self.admin,
                                    json={'evidence': '已人工核验用户身份与订单记录'})
        self.assertEqual(approved.status_code, 200, approved.text)
        code = approved.json()['code']
        self.assertEqual(self.client.get('/admin/password-resets', headers=self.admin).json(), [])
        self.assertEqual(self.client.post(f"/admin/password-resets/{pending[0]['user_id']}/approve", headers=self.admin,
                                          json={'evidence': '重复操作不应泄露验证码'}).status_code, 409)
        old_refresh = self.client.post('/auth/login', json={'username': '测试用户', 'password': '1234'}).json()['refresh_token']
        self.assertEqual(self.client.post("/auth/password-reset/complete", json={"username": "测试用户", "email": "user@example.com", "code": "000000", "new_password": "5678"}).status_code, 400)
        result = self.client.post("/auth/password-reset/complete", json={"username": "测试用户", "email": "user@example.com", "code": code, "new_password": "5678"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.post('/auth/refresh', json={'refresh_token': old_refresh}).status_code, 401)
        self.assertEqual(self.client.post("/auth/login", json={"username": "测试用户", "password": "1234"}).status_code, 401)
        self._login("测试用户", "5678")

    def test_ambiguous_upstream_submission_requires_admin_review(self):
        order = self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": "recharge-ambiguous"},
                                 json={"amount_yuan": 10, "method": "wechat"}).json()
        self.client.post(f"/admin/recharge-orders/{order['id']}/confirm", headers=self.admin,
                         json={"payment_reference": "WX-AMBIGUOUS-01"}).raise_for_status()
        payload = {"model": "MiniMax-H3", "content": [{"type": "text", "text": "测试异常提交"}],
                   "resolution": "480P", "ratio": "16:9", "duration": 4}
        job = self.client.post("/jobs", headers={**self.user, "Idempotency-Key": "generate-ambiguous"},
                               json={"payload": payload}).json()
        self.app.state.upstream.submit = lambda _, **kwargs: (_ for _ in ()).throw(RuntimeError("上游响应不明"))
        with patch("cloud_service.worker.log.exception"):
            run_once(self.app.state.sessions, self.app.state.config.object_dir, self.app.state.upstream)
        review = self.client.get("/admin/jobs/needs-review", headers=self.admin).json()
        self.assertEqual([x["id"] for x in review], [job["id"]])
        self.assertEqual(self.client.get("/wallet", headers=self.user).json(), {"available": 460, "reserved": 40})
        resolved = self.client.post(f"/admin/jobs/{job['id']}/resolve", headers=self.admin,
                                    json={"action": "release", "evidence": "已核对上游任务列表无对应请求"})
        self.assertEqual(resolved.status_code, 200, resolved.text)
        self.assertEqual(self.client.get("/wallet", headers=self.user).json(), {"available": 500, "reserved": 0})

    def test_existing_database_keeps_data_without_video_archive(self):
        url = self.app.state.config.database_url
        with self.app.state.sessions() as session:
            user = session.query(User).filter_by(name='测试用户').one()
            session.add(PasswordReset(user_id=user.id, code_hash='a' * 64,
                                      expires_at=utcnow() + timedelta(minutes=10), sent_at=utcnow(),
                                      attempts=0, status='approved'))
            session.commit()
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(text('ALTER TABLE cloud_platform_jobs ADD COLUMN archive_ref VARCHAR(100)'))
            connection.execute(text('ALTER TABLE cloud_password_resets DROP COLUMN status'))
            connection.execute(text('UPDATE cloud_schema_version SET version = 3'))
        engine.dispose()
        factory = make_session_factory(url)
        engine = factory.kw['bind']
        self.assertIn('archive_ref', {column['name'] for column in inspect(engine).get_columns('cloud_platform_jobs')})
        self.assertIn('status', {column['name'] for column in inspect(engine).get_columns('cloud_password_resets')})
        with engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT version FROM cloud_schema_version')).scalar_one(), 5)
            self.assertEqual(connection.execute(text('SELECT COUNT(*) FROM cloud_users')).scalar_one(), 2)
            self.assertEqual(connection.execute(text('SELECT status FROM cloud_password_resets')).scalar_one(), 'expired')
        engine.dispose()

    def test_admin_can_reject_recovery_request(self):
        self.client.post('/auth/password-reset/start', json={'username': '测试用户', 'email': 'user@example.com'}).raise_for_status()
        pending = self.client.get('/admin/password-resets', headers=self.admin).json()
        rejected = self.client.post(f"/admin/password-resets/{pending[0]['user_id']}/reject", headers=self.admin,
                                    json={'evidence': '独立联系后身份信息无法对应'})
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(self.client.get('/admin/password-resets', headers=self.admin).json(), [])
        self.assertEqual(self.client.post('/auth/password-reset/complete', json={
            'username': '测试用户', 'email': 'user@example.com', 'code': '123456', 'new_password': '5678'}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
