"""真实页面检查六画幅预设载入、选择及无服务时的桌面兜底。"""
import threading
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from app.h3_workflow import ALL_RESOLUTION_PRESETS, SELECTABLE_RESOLUTION_PRESETS
from tests.test_cloud_h3_browser import Handler, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/h3-resolution-validation"


class ResolutionHandler(Handler):
    def translate_path(self, path):
        relative = urlparse(path).path
        if relative.startswith("/web/"):
            return str(ROOT / "web" / relative.removeprefix("/web/"))
        if relative.startswith("/assets/"):
            return str(ROOT / "web" / relative.removeprefix("/assets/"))
        return super().translate_path(path)


def test_all_local_resolution_menus():
    OUT.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), ResolutionHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    names = list(SELECTABLE_RESOLUTION_PRESETS)
    failures = []

    def api(route):
        path = urlparse(route.request.url).path
        if path == "/api/config":
            body = {"resolutions": list(ALL_RESOLUTION_PRESETS), "defaults": {
                "resolution": "0.2MP 16:9 - 608x352", "duration": 7, "steps": 13},
                "acceleration_mode": "standard"}
        elif path == "/api/clone/config":
            body = {"resolutions": list(ALL_RESOLUTION_PRESETS), "settings": {
                "depth_mode": "portrait", "depth_model": "small", "steps": 17,
                "seed": "", "upscale": False}, "models": {}}
        elif path.endswith("/command/companion_integration"):
            body = {"providers": [], "videoStudio": False, "audio": False}
        elif path == "/api/status":
            body = {"ready": False, "works_count": 0, "queue": {}, "h3_nodes": {"missing": [], "ok": False}}
        else:
            body = {"items": [], "jobs": [], "total": 0, "settings": {}, "paused": False}
        route.fulfill(json=body)

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda error: failures.append(str(error)))
            page.route("**/api/**", api)
            origin = f"http://127.0.0.1:{server.server_port}"
            for path, selector, aspect_selector, size_selector, loaded in (
                ("/", ".resolution-select", ".aspect-select", ".resolution-size-select", "document.querySelector('.duration-input').value === '7'"),
                ("/web/index.html", ".resolution-select", ".aspect-select", ".resolution-size-select", "document.querySelector('.duration-input').value === '7'"),
                ("/web/clone-center/legacy.html", "#resolution", "#resolutionAspect", "#resolutionSize", "document.querySelector('#steps').value === '17'"),
            ):
                page.goto(origin + path)
                page.wait_for_function(loaded)
                select = page.locator(selector)
                assert select.locator("option").evaluate_all("els => els.map(el => el.value)") == names
                if selector == ".resolution-select":
                    page.locator('.dock [data-target="workbench"]').click()
                aspect = page.locator(aspect_selector)
                size = page.locator(size_selector)
                assert aspect.locator('option').count() == 6
                visited = []
                for ratio in ('21:9', '16:9', '4:3', '1:1', '3:4', '9:16'):
                    aspect.select_option(ratio, force=True)
                    expected = [name for name in names if f' {ratio} - ' in name or ratio == '1:1' and name.startswith('Square')]
                    assert size.locator('option').evaluate_all('els => els.map(el => el.value)') == expected
                    for name in expected:
                        size.select_option(name, force=True)
                        assert select.input_value() == name
                        visited.append(name)
                assert visited == names
                portrait = "1.03MP 9:16 - 768x1344 (768P)"
                size.select_option(portrait, force=True)
                if path == "/":
                    assert "768 × 1344" in page.locator(".preview-spec").inner_text()
                    for width in (1440, 1100, 800, 560):
                        page.set_viewport_size({'width': width, 'height': 900})
                        assert page.locator('.canvas-controls').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
                        assert page.locator('.aspect-select').bounding_box()['width'] >= 40
                    page.set_viewport_size({'width': 1440, 'height': 900})
                    page.screenshot(path=str(OUT / "desktop-portrait-768p.png"))
                elif "clone-center" in path:
                    page.locator("#parametersToggle").click()
                    page.screenshot(path=str(OUT / "clone-portrait-768p.png"))
            assert not failures, failures

            # 不访问生成服务时，桌面 HTML 仍能显示全部档位。
            fallback = browser.new_page()
            fallback.route("**/api/**", lambda route: route.abort())
            fallback.goto(origin)
            assert fallback.locator(".resolution-select option").evaluate_all("els => els.map(el => el.value)") == names
            fallback.locator('.aspect-select').select_option('9:16', force=True)
            assert fallback.locator('.resolution-size-select option').count() == 9

            restored = browser.new_page()
            restored.route('**/api/**', api)
            draft = json.dumps({'mode': 'keyframes', 'prompt': '', 'resolution': portrait})
            restored.add_init_script(f"localStorage.setItem('minimax-workbench-draft', {json.dumps(draft)})")
            restored.goto(origin)
            restored.wait_for_function("document.querySelector('.duration-input').value === '7'")
            assert restored.locator('.aspect-select').input_value() == '9:16'
            assert restored.locator('.resolution-size-select').input_value() == portrait
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
