"""真实 Edge + 隔离 API：网页登录恢复、并发刷新、一键确认和收回。"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import threading
import time
from unittest.mock import patch

import jwt
import uvicorn
from playwright.sync_api import sync_playwright

from cloud_service import security
from tests import test_cloud_service as base

ROOT = Path(__file__).resolve().parents[1]


def main():
    fixture = base.CloudServiceTest()
    fixture.setUp()
    app = fixture.app
    counts = {"refresh": 0}

    async def counted_app(scope, receive, send):
        if scope.get("path") == "/admin/session/refresh":
            counts["refresh"] += 1
        return await app(scope, receive, send)

    issue = security.issue_tokens

    def expired_login(session, user, secret):
        result = issue(session, user, secret)
        result["access_token"] = jwt.encode({"sub": user.id, "role": user.role, "ver": user.auth_version or 0,
            "iat": datetime.now(timezone.utc) - timedelta(minutes=20),
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5)}, secret, algorithm="HS256")
        return result

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(uvicorn.Config(counted_app, host="127.0.0.1", port=port, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            if server.started:
                break
            time.sleep(.1)
        with patch("cloud_service.app.issue_tokens", expired_login), sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/admin/")
            page.locator("#loginForm").wait_for()
            before = counts["refresh"]
            page.locator('[name="username"]').fill("运营")
            page.locator('[name="password"]').fill("admin-password-123")
            page.locator('#loginForm [type="submit"]').click()
            page.locator('#dock [data-page="orders"]').wait_for()
            # 5 路接口同时遇到真实过期 JWT，整个客户端只刷新一次。
            assert counts["refresh"] == before + 1, counts
            page.reload()
            page.locator('#dock [data-page="orders"]').wait_for()
            tab = context.new_page()
            tab.goto(url + "/admin/")
            tab.locator('#dock [data-page="orders"]').wait_for()
            page.reload()
            page.locator('#dock [data-page="orders"]').wait_for()
            page.locator('#dock [data-page="orders"]').click()
            order = fixture.client.post("/recharge-orders", headers={**fixture.user, "Idempotency-Key": "browser-preallocation"},
                                        json={"amount_yuan": 10, "method": "wechat"}).json()
            assert fixture.client.get("/wallet", headers=fixture.user).json()["available"] == 500
            page.get_by_text("已预分配 · 待核对", exact=True).wait_for()
            assert page.locator("#paymentReference").count() == 0
            page.locator(f'[data-confirm="{order["id"]}"]').click()
            page.locator("#main").get_by_text("已确认实收", exact=True).wait_for()
            assert fixture.client.get("/wallet", headers=fixture.user).json()["available"] == 500
            second = fixture.client.post("/recharge-orders", headers={**fixture.user, "Idempotency-Key": "browser-revoke"},
                                         json={"amount_yuan": 1, "method": "alipay"}).json()
            page.locator(f'[data-unpaid="{second["id"]}"]').wait_for()
            page.locator(f'[data-unpaid="{second["id"]}"]').click()
            page.locator('[data-unpaid-submit]').click()
            page.get_by_text("未实收", exact=True).wait_for()
            assert fixture.client.get("/wallet", headers=fixture.user).json()["available"] == 500
            output = ROOT / "outputs/review/recharge218"
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / "operator-recharge.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.locator('#dock [data-page="orders"]').is_visible()
            page.screenshot(path=str(output / "operator-mobile.png"), full_page=True)
            # 不同浏览器独立会话；登出第一个浏览器不影响第二个或桌面。
            other = browser.new_context()
            other_page = other.new_page()
            other_page.goto(url + "/admin/")
            other_page.locator('[name="username"]').fill("运营")
            other_page.locator('[name="password"]').fill("admin-password-123")
            other_page.locator('#loginForm [type="submit"]').click()
            other_page.locator('#dock [data-page="settings"]').wait_for()
            page.locator('#dock [data-page="settings"]').click()
            page.locator('[data-action="logout"]').click()
            page.locator("#loginForm").wait_for()
            other_page.reload()
            other_page.locator('#dock [data-page="orders"]').wait_for()
            assert fixture.client.get("/admin/overview", headers=fixture.admin).status_code == 200
            assert not errors, errors
            browser.close()
        print("PASS: real Edge web session restore, concurrent 401 single refresh, tabs/devices, one-click confirm, reclaim and mobile layout")
    finally:
        server.should_exit = True
        thread.join(8)
        fixture.tearDown()


if __name__ == "__main__":
    main()
