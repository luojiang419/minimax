"""正式页面可保存 VOSR，且不要求安装 Topaz。"""

import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.tmp/ui-test-deps'))

from playwright.sync_api import expect, sync_playwright

from tests.test_topaz_settings_browser import ROOT, Handler


def test_vosr_settings_browser():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1024, "height": 800})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.wait_for_function("window.__ready")
            page.locator(".topaz-path").fill("D:/missing")
            page.locator(".upscale-engine").select_option("vosr2")
            expect(page.locator(".vosr2-install-info")).to_be_visible()
            expect(page.locator(".vosr2-install-info")).to_contain_text("6.49 GiB")
            page.locator(".upscale-save").click()
            expect(page.locator(".upscale-settings-state")).to_have_text(
                "已保存 · VOSR 2.0 2×"
            )
            assert page.evaluate("window.__saved.engine") == "vosr2"
            output = ROOT / "outputs/vosr2-validation"
            output.mkdir(parents=True, exist_ok=True)
            for width in [640, 1024]:
                page.set_viewport_size({"width": width, "height": 900})
                page.locator(".vosr2-install-info").scroll_into_view_if_needed()
                assert page.locator(".vosr2-install-info").evaluate(
                    "(e)=>e.scrollWidth<=e.clientWidth"
                )
                page.screenshot(path=str(output / f"settings-{width}.png"))
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
