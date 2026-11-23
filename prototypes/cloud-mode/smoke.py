"""Cloud mode prototype browser smoke check. Run from repository root."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *_args):
        pass


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1365, "height": 900})
            errors = []
            client = context.new_page()
            client.on("pageerror", lambda error: errors.append(str(error)))
            base = f"http://127.0.0.1:{server.server_port}/prototypes/cloud-mode/"
            client.goto(base)
            assert client.get_by_role("heading", name="概览").is_visible()
            client.locator('[data-mode="cloud"]').click()
            client.locator('input[name="email"]').fill("demo@example.com")
            client.locator('input[name="password"]').fill("demo-pass-123")
            client.get_by_role("button", name="登录云端").click()
            assert client.get_by_role("heading", name="云端概览").is_visible()
            client.screenshot(path=str(ROOT / "prototypes/cloud-mode/preview-client.png"), full_page=True)
            client.locator('[data-action="recharge"]').first.click()
            client.locator('[data-action="submit-recharge"]').click()
            admin = context.new_page()
            admin.on("pageerror", lambda error: errors.append(str(error)))
            admin.goto(base + "admin.html")
            assert admin.get_by_text("R-", exact=False).first.is_visible()
            admin.screenshot(path=str(ROOT / "prototypes/cloud-mode/preview-admin.png"), full_page=True)
            admin.locator('[data-confirm]').first.click()
            client.wait_for_timeout(100)
            assert "1,780" in client.locator('.balance-card .value').inner_text()
            client.locator('[data-action="recharge"]').first.click()
            client.locator('[data-action="submit-recharge"]').click()
            admin.locator('[data-unpaid]').first.click()
            assert client.get_by_role("heading", name="未支付").is_visible()
            client.locator('[data-recheck]').click()
            admin.locator('[data-confirm]').first.click()
            client.wait_for_function("document.querySelector('.balance-card .value')?.textContent.includes('2,280')")
            assert "2,280" in client.locator('.balance-card .value').inner_text()
            client.locator('[data-go="create"]').first.click()
            client.locator('#resolution').select_option("1080P")
            client.locator('#duration').fill("6")
            assert "228" in client.locator('#cost').inner_text()
            client.locator('#prompt').fill("星空下的城市延时摄影")
            client.locator('[data-action="generate"]').click()
            assert client.get_by_role("heading", name="生成任务").is_visible()
            client.locator('[data-go="overview"]').first.click()
            client.locator('[data-action="support"]').first.click()
            client.locator('#chatInput').evaluate("""el => {
              const raw = atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lU0AAAAASUVORK5CYII=');
              const bytes = Uint8Array.from(raw, c => c.charCodeAt(0));
              const data = new DataTransfer();
              data.items.add(new File([bytes], 'fault.png', {type:'image/png'}));
              el.dispatchEvent(new ClipboardEvent('paste', {clipboardData:data, bubbles:true}));
            }""")
            client.locator('#pastePreview img').wait_for()
            client.locator('#chatInput').fill("演示客服消息")
            client.locator('[data-action="send-support"]').click()
            admin.locator('[data-go="support"]').first.click()
            assert admin.get_by_text("演示客服消息").last.is_visible()
            assert admin.locator('img[alt="故障截图"]').last.is_visible()
            admin.locator('#replyText').fill("已经收到，我们正在查看")
            admin.locator('[data-action="reply"]').click()
            assert client.get_by_text("已经收到，我们正在查看").is_visible()
            assert not errors, errors
            print("PASS: mode/auth/recharge/review/unpaid/recheck/quote/task/support/image paste cross-window")
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
