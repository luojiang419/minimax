"""验证 Web 克隆入口和克隆中心手机分区导航。

运行：python tests/test_web_clone_navigation_browser.py
依赖 Playwright 与本机 Microsoft Edge。
"""

from __future__ import annotations

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import sys
import threading
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/embedded-test":
            content = b'<iframe src="/clone-center/" style="width:390px;height:780px;border:0"></iframe>'
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        if path == "/api/clone/config":
            self._json({
                "resolutions": ["0.2MP 16:9 - 608x352"],
                "settings": {"reference_mode": "extracted_depth", "depth_mode": "portrait", "depth_model": "small", "upscale": True, "steps": 12, "seed": ""},
                "models": {},
                "depth_models": [],
            })
            return
        if path == "/api/clone/tasks":
            self._json({"items": [], "paused": False})
            return
        if path == "/api/config":
            self._json({"resolutions": [], "defaults": {}})
            return
        if path.startswith("/assets/"):
            self.path = path.removeprefix("/assets")
        super().do_GET()

    def _json(self, data):
        content = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def no_horizontal_overflow(page) -> bool:
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)

            desktop = browser.new_page(viewport={"width": 1280, "height": 800})
            desktop.goto(base + "/legacy.html")
            assert desktop.get_by_role("link", name="打开克隆中心").is_visible()
            assert desktop.locator(".mobile-dock").is_hidden()

            clone = browser.new_page(viewport={"width": 1280, "height": 800})
            clone.goto(base + "/clone-center/")
            mode = clone.locator("#referenceMode")
            assert mode.is_hidden()
            assert clone.locator("#uploadVideo").is_visible()
            assert clone.locator("#addMaterials").is_visible()
            assert clone.locator("#supplement").is_visible()
            assert clone.locator("#queuePanel").is_visible()
            assert clone.locator("#queueToggle").is_visible()
            assert no_horizontal_overflow(clone)

            mobile = browser.new_page(viewport={"width": 390, "height": 844})
            errors = []
            mobile.on("pageerror", lambda error: errors.append(str(error)))
            mobile.goto(base + "/legacy.html")
            assert mobile.locator(".mobile-dock").is_visible()
            assert mobile.locator(".mobile-dock > *").count() == 6
            assert mobile.locator(".title-actions .clone-center-link").is_hidden()
            assert no_horizontal_overflow(mobile)

            mobile.locator('.mobile-dock-link[href="/clone-center/"]').click()
            mobile.get_by_role("heading", name="克隆中心").wait_for()
            assert mobile.locator(".clone-mobile-dock").is_visible()
            assert mobile.locator(".guide").is_visible()
            assert mobile.locator(".workspace").is_hidden()

            mobile.locator('[data-clone-mobile-target="workspace"]').click()
            assert mobile.locator(".workspace").is_visible()
            assert mobile.locator(".guide").is_hidden()
            assert no_horizontal_overflow(mobile)

            mobile.locator('[data-clone-mobile-target="queue"]').click()
            assert mobile.locator("#queuePanel").is_visible()
            assert mobile.locator("body").get_attribute("data-clone-mobile-view") == "queue"
            assert not errors, errors

            embedded = browser.new_page(viewport={"width": 420, "height": 800})
            embedded.goto(base + "/embedded-test")
            frame = embedded.frame_locator("iframe")
            frame.locator("#queuePanel").wait_for(state="attached")
            assert frame.locator(".clone-mobile-dock").is_visible()
            assert frame.locator(".pagehead").is_visible()
            assert frame.locator(".web-back-link").is_hidden()
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
