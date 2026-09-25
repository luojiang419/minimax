"""Cloud platform account, payment, generation and support integration checks."""
from io import BytesIO
import base64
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
from cloud_service.db import User, Wallet, make_session_factory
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
        def save_mock_video(_url, job_id, directory):
            path = directory / 'videos' / f'{job_id}.mp4'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'\x00\x00\x00\x18ftypisomtestvideo')
            return f'videos/{job_id}.mp4'
        with patch('cloud_service.worker.archive_video', side_effect=save_mock_video):
            self.assertTrue(run_once(self.app.state.sessions, self.app.state.config.object_dir, self.app.state.upstream))
        settled = self.client.get(f"/jobs/{job.json()['id']}", headers=self.user).json()
        self.assertEqual((settled["status"], settled["resolution"], settled["charged_points"]), ("succeeded", "768P", 120))
        self.assertTrue(settled['archive_ready'])
        video = self.client.get(f"/jobs/{job.json()['id']}/video", headers=self.user)
        self.assertEqual(video.status_code, 200)
        self.assertIn(b'ftyp', video.content)
        self.assertEqual(self.client.get(f"/jobs/{job.json()['id']}/video").status_code, 401)
        other = self.client.post('/auth/register', json={'email': 'other@example.com', 'username': '其他用户', 'password': '1234'})
        self.assertEqual(other.status_code, 200)
        other_auth = self._login('其他用户', '1234')
        self.assertEqual(self.client.get(f"/jobs/{job.json()['id']}/video", headers=other_auth).status_code, 404)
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

    def test_password_reset_verifies_email_and_revokes_sessions(self):
        wrong = self.client.post("/auth/password-reset/start", json={"username": "测试用户", "email": "other@example.com"})
        self.assertEqual(wrong.status_code, 200)
        self.assertNotIn("dev_code", wrong.json())
        started = self.client.post("/auth/password-reset/start", json={"username": "测试用户", "email": "user@example.com"})
        self.assertEqual(started.status_code, 200, started.text)
        code = started.json()["dev_code"]
        self.assertEqual(self.client.post("/auth/password-reset/complete", json={"username": "测试用户", "email": "user@example.com", "code": "000000", "new_password": "5678"}).status_code, 400)
        result = self.client.post("/auth/password-reset/complete", json={"username": "测试用户", "email": "user@example.com", "code": code, "new_password": "5678"})
        self.assertEqual(result.status_code, 200, result.text)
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

    def test_archive_failure_keeps_points_reserved(self):
        order = self.client.post('/recharge-orders', headers={**self.user, 'Idempotency-Key': 'recharge-archive'},
                                 json={'amount_yuan': 10, 'method': 'wechat'}).json()
        self.client.post(f"/admin/recharge-orders/{order['id']}/confirm", headers=self.admin,
                         json={'payment_reference': 'WX-ARCHIVE-0001'}).raise_for_status()
        payload = {'model': 'MiniMax-H3', 'content': [{'type': 'text', 'text': '归档测试'}],
                   'resolution': '480P', 'ratio': '16:9', 'duration': 4}
        job = self.client.post('/jobs', headers={**self.user, 'Idempotency-Key': 'generate-archive'},
                               json={'payload': payload}).json()
        run_once(self.app.state.sessions, self.app.state.config.object_dir, self.app.state.upstream)
        with patch('cloud_service.worker.archive_video', side_effect=OSError('disk full')):
            with patch('cloud_service.worker.log.exception'):
                run_once(self.app.state.sessions, self.app.state.config.object_dir, self.app.state.upstream)
        state = self.client.get(f"/jobs/{job['id']}", headers=self.user).json()
        self.assertEqual(state['status'], 'needs_review')
        self.assertFalse(state['archive_ready'])
        self.assertEqual(self.client.get('/wallet', headers=self.user).json(), {'available': 460, 'reserved': 40})
        self.assertEqual(self.client.get(f"/jobs/{job['id']}/video", headers=self.user).status_code, 404)

    def test_existing_database_migrates_archive_column(self):
        url = self.app.state.config.database_url
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(text('ALTER TABLE cloud_platform_jobs DROP COLUMN archive_ref'))
            connection.execute(text('DROP TABLE cloud_schema_version'))
        engine.dispose()
        factory = make_session_factory(url)
        engine = factory.kw['bind']
        self.assertIn('archive_ref', {column['name'] for column in inspect(engine).get_columns('cloud_platform_jobs')})
        with engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT version FROM cloud_schema_version')).scalar_one(), 2)
            self.assertEqual(connection.execute(text('SELECT COUNT(*) FROM cloud_users')).scalar_one(), 2)
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
