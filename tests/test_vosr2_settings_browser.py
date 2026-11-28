"""正式页面移除旧超分选项，仍可保存通用超分。"""

import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.tmp/ui-test-deps'))

from playwright.sync_api import expect, sync_playwright

from tests.test_topaz_settings_browser import ROOT, Handler


def test_retired_upscale_settings_browser():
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
            expect(page.locator('.upscale-engine option[value="vosr2"]')).to_have_count(0)
            expect(page.locator('.upscale-engine option[value="seedvr2"]')).to_have_count(0)
            page.locator(".upscale-engine").select_option("realesrgan")
            page.locator(".upscale-save").click()
            expect(page.locator(".upscale-settings-state")).to_have_text(
                "已保存 · Real-ESRGAN 2×"
            )
            assert page.evaluate("window.__saved.engine") == "realesrgan"
            output = ROOT / "outputs/vosr2-validation"
            output.mkdir(parents=True, exist_ok=True)
            for width in [640, 1024]:
                page.set_viewport_size({"width": width, "height": 900})
                page.locator(".upscale-engine").scroll_into_view_if_needed()
                assert page.locator(".upscale-engine").evaluate(
                    "(e)=>e.scrollWidth<=e.clientWidth"
                )
                page.screenshot(path=str(output / f"settings-{width}.png"))
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
