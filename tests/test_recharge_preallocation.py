"""隔离钱包验证预分配、实收确认、追回、历史订单与独立管理会话。"""
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from cloud_service.db import Audit, RechargeOrder, Wallet, WalletEntry
from tests import test_cloud_service as base


class RechargePreallocationTest(TestCase):
    setUp = base.CloudServiceTest.setUp
    tearDown = base.CloudServiceTest.tearDown
    _login = base.CloudServiceTest._login
    _gift = base.CloudServiceTest._gift

    def create_order(self, key="preallocation-001", amount=10):
        return self.client.post("/recharge-orders", headers={**self.user, "Idempotency-Key": key},
                                json={"amount_yuan": amount, "method": "wechat"})

    def wallet(self):
        return self.client.get("/wallet", headers=self.user).json()

    def test_instant_credits_confirm_without_reference_and_no_double_credit(self):
        response = self.create_order()
        self.assertEqual(response.status_code, 200, response.text)
        order = response.json()
        self.assertEqual(order["status"], "preallocated")
        self.assertTrue(order["record_no"].startswith("RC-"))
        self.assertEqual(self.wallet(), {"available": 500, "reserved": 0})
        self.assertEqual(self.create_order().json()["id"], order["id"])
        self.assertEqual(self.create_order(amount=20).status_code, 409)
        self.assertEqual(self.create_order(key="another-request").status_code, 409)
        self.assertEqual(self.client.get("/admin/revenue", headers=self.admin).json()["totals"]["recharge_cents"], 0)
        self.assertEqual(self.client.get("/admin/overview", headers=self.admin).json()["pending_orders"][0]["id"], order["id"])
        path = f"/admin/recharge-orders/{order['id']}/confirm"
        self.assertEqual(self.client.post(path, headers=self.user).status_code, 403)
        with patch.object(self.app.state.upstream, "balance", side_effect=RuntimeError("offline")):
            self.assertEqual(self.create_order().json()["id"], order["id"])
            confirmed = self.client.post(path, headers=self.admin)
            self.assertEqual(confirmed.status_code, 200, confirmed.text)
            self.assertEqual(self.client.post(path, headers=self.admin, json={}).status_code, 200)
        self.assertEqual(self.wallet()["available"], 500)
        self.assertEqual(self.client.get("/admin/revenue", headers=self.admin).json()["totals"]["recharge_cents"], 1000)
        self.assertEqual(self.client.post(path.replace("confirm", "mark-unpaid"), headers=self.admin).status_code, 409)
        with self.app.state.sessions() as session:
            rows = session.scalars(select(WalletEntry).where(WalletEntry.source_id == order["id"])).all()
            self.assertEqual(sorted((row.kind, row.available_delta) for row in rows),
                             [("recharge", 0), ("recharge_provisional", 500)])

    def test_reclaim_spent_and_reserved_credits_without_losing_debt_or_touching_reservations(self):
        order = self.create_order().json()
        payload = {"model": "MiniMax-H3", "content": [{"type": "text", "text": "预分配验证"}],
                   "resolution": "480P", "ratio": "16:9", "duration": 5}
        job = self.client.post("/jobs", headers={**self.user, "Idempotency-Key": "preallocated-job"},
                               json={"payload": payload}).json()
        self.assertEqual(self.wallet(), {"available": 450, "reserved": 50})
        path = f"/admin/recharge-orders/{order['id']}/mark-unpaid"
        self.assertEqual(self.client.post(path, headers=self.admin).status_code, 200)
        self.assertEqual(self.client.post(path, headers=self.admin).status_code, 200)
        self.assertEqual(self.wallet(), {"available": -50, "reserved": 50})
        self.assertEqual(self.create_order(key="cannot-reborrow").status_code, 409)
        self.assertEqual(self.client.post("/jobs", headers={**self.user, "Idempotency-Key": "job-blocked"},
                                          json={"payload": payload}).status_code, 409)
        self.client.post(f"/jobs/{job['id']}/cancel", headers=self.user).raise_for_status()
        self.assertEqual(self.wallet(), {"available": 0, "reserved": 0})
        self.client.post(f"/recharge-orders/{order['id']}/recheck", headers=self.user).raise_for_status()
        self.assertEqual(self.wallet()["available"], 0)
        self.client.post(path, headers=self.admin).raise_for_status()
        self.assertEqual(self.wallet()["available"], 0)
        self.client.post(f"/recharge-orders/{order['id']}/recheck", headers=self.user).raise_for_status()
        self.client.post(path.replace("mark-unpaid", "confirm"), headers=self.admin).raise_for_status()
        self.assertEqual(self.wallet()["available"], 500)
        with self.app.state.sessions() as session:
            self.assertEqual(session.query(WalletEntry).filter_by(kind="recharge_revoke").count(), 1)
            self.assertEqual(session.query(Audit).filter_by(action="confirm_recharge").count(), 1)

    def test_negative_balance_does_not_create_pool_capacity(self):
        order = self.create_order().json()
        user_id = order["user_id"]
        with self.app.state.sessions() as session:
            wallet = session.get(Wallet, user_id)
            wallet.available = 10
            session.commit()
        self.client.post(f"/admin/recharge-orders/{order['id']}/mark-unpaid", headers=self.admin).raise_for_status()
        self.assertEqual(self.wallet()["available"], -490)
        overview = self.client.get("/admin/overview", headers=self.admin).json()
        self.assertEqual(overview["wallet_available"], 0)
        self.assertEqual(overview["allocatable_user_points"], 20000)

    def test_legacy_pending_only_credits_at_confirm_and_manual_auto_number(self):
        user_id = self.client.get("/me", headers=self.user).json()["id"]
        old_id = str(uuid4())
        with self.app.state.sessions() as session:
            session.add(RechargeOrder(id=old_id, user_id=user_id, request_key="old-request", amount_cents=100,
                                      points=50, method="wechat", status="pending_review"))
            session.commit()
        self.assertEqual(self.wallet()["available"], 0)
        self.client.post(f"/admin/recharge-orders/{old_id}/confirm", headers=self.admin).raise_for_status()
        self.assertEqual(self.wallet()["available"], 50)
        order = self.create_order().json()
        response = self.client.post(f"/admin/users/{user_id}/recharge",
            headers={**self.admin, "Idempotency-Key": "manual-auto-number"},
            json={"amount_yuan": 10, "method": "wechat", "order_id": order["id"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["id"], order["id"])
        self.assertEqual(self.wallet()["available"], 550)

    def test_pool_failure_and_shortage_never_issue_provisional_credits(self):
        with patch.object(self.app.state.upstream, "balance", side_effect=RuntimeError("offline")):
            self.assertEqual(self.create_order().status_code, 503)
        self.app.state.upstream.mock_points = 1
        self.assertEqual(self.create_order().status_code, 409)
        self.assertEqual(self.wallet()["available"], 0)
        self.assertEqual(self.client.get("/recharge-orders", headers=self.user).json(), [])

    def test_browser_and_desktop_sessions_are_independent_and_cookie_is_not_exposed(self):
        origin = {"Origin": "http://testserver"}
        login = {"username": "运营", "password": "admin-password-123"}
        desktop = self.client.post("/auth/login", json=login).json()
        with TestClient(self.app) as browser, TestClient(self.app) as other:
            self.assertEqual(browser.post("/admin/session/login", json=login).status_code, 403)
            self.assertEqual(browser.post("/admin/session/login", json=login,
                                          headers={"Origin": "https://evil.example"}).status_code, 403)
            for client in (browser, other):
                logged = client.post("/admin/session/login", json=login, headers=origin)
                self.assertEqual(logged.status_code, 200, logged.text)
                self.assertEqual(logged.json()["refresh_token"], "cookie")
                self.assertIn("HttpOnly", logged.headers["set-cookie"])
                self.assertIn("SameSite=strict", logged.headers["set-cookie"])
                for _ in range(2):
                    self.assertEqual(client.post("/admin/session/refresh", headers=origin).status_code, 200)
            browser.post("/admin/session/logout", headers=origin).raise_for_status()
            self.assertEqual(browser.post("/admin/session/refresh", headers=origin).status_code, 401)
            self.assertEqual(other.post("/admin/session/refresh", headers=origin).status_code, 200)
            self.assertEqual(self.client.post("/auth/refresh", json={"refresh_token": desktop["refresh_token"]}).status_code, 200)
            denied = other.post("/admin/session/login", headers=origin, json={"username": "测试用户", "password": "1234"})
            self.assertEqual(denied.status_code, 401)
