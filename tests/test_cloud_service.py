"""Cloud platform account, payment, generation and support integration checks."""
from io import BytesIO
import base64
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
from cloud_service.db import PasswordReset, User, Wallet, make_session_factory, utcnow
from cloud_service.security import hash_password
from cloud_service.upstream import Upstream
from cloud_service.worker import run_once


class FakeUpstream(Upstream):
    def __init__(self):
        super().__init__("", "mock", 10000)

    def task(self, task_id):
        return {"task": {"id": task_id, "status": "succeeded", "resolution": "768P", "duration": 6,
                         "usage": {"total_seconds": 6}, "content": {"url": "https://example.com/video.mp4"}}}


class CloudServiceTest(unittest.TestCase):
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
        self.assertEqual(self.client.get("/wallet", headers=self.user).json(), {"available": 0, "reserved": 0})

    def test_recharge_packages_use_exact_cents_and_points(self):
        object.__setattr__(self.app.state.config, "max_recharge_yuan", 3419)
        packages = self.client.get("/pricing").json()["recharge_packages"]
        self.assertEqual([(item["amount_cents"], item["points"]) for item in packages],
                         [(990, 500), (1880, 1100), (7410, 4500), (18810, 12000), (37810, 25000),
                          (151810, 105000), (341810, 238000)])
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
        self.assertEqual(self.client.get("/wallet", headers=self.user).json()["available"], 0)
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
        self.app.state.upstream.submit = lambda _: (_ for _ in ()).throw(RuntimeError("上游响应不明"))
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
            self.assertEqual(connection.execute(text('SELECT version FROM cloud_schema_version')).scalar_one(), 4)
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
