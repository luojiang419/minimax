"""真实浏览器超时后仍可操作服务，刷新可恢复；不调用 GPU。"""
import threading
from http.server import ThreadingHTTPServer

import pytest
from playwright.sync_api import expect

from tests.test_service_runtime_browser import ServiceHandler, ROOT, sync_playwright
from tests.test_dynamic_endpoints_browser import api_fixture


class StatusHandler(ServiceHandler):
    def do_GET(self):
        if self.path.split('?')[0] == '/demo-runtime.js':
            data = ((ROOT/'desktop-workbench/src/demo-runtime.js').read_text(encoding='utf-8')
                    + '\nwindow.__refreshOverview=refreshOverview;').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript; charset=utf-8')
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def test_status_timeout_keeps_running_service_controls_and_refresh_recovers():
    server = ThreadingHTTPServer(('127.0.0.1', 0), StatusHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1365,'height':900})
            page.add_init_script('AbortSignal.any = undefined;')
            errors, held = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route('**/api/**', lambda route: api_fixture(route, [], []))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function("typeof window.__refreshOverview==='function'")
            page.evaluate('window.__serviceRunning=true')
            page.evaluate('window.__refreshOverview({force:true})')
            page.locator('.dock [data-target="overview"]').click()
            expect(page.locator('.stop-service')).to_be_enabled()
            page.route('**/api/status', lambda route: held.append(route))
            page.evaluate('window.__refreshOverview({force:true})')
            expect(page.locator('.hero-status p')).to_contain_text('状态读取超时', timeout=12000)
            expect(page.locator('.stop-service')).to_be_enabled()
            expect(page.locator('.restart-service')).to_be_enabled()
            expect(page.locator('.start-service')).to_have_text('运行中')
            page.unroute('**/api/status')
            for route in held:
                route.abort()
            page.locator('.refresh-service-status').click()
            expect(page.locator('.hero-status strong')).to_have_text('minimaxH3服务已就绪')
            page.get_by_role('button', name='打开 ComfyUI 画布', exact=True).click()
            assert 'open_canvas' in page.evaluate('window.__commands')
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize('node', [False, True], ids=['local', 'node'])
def test_status_and_works_without_abort_signal_any(node):
    server = ThreadingHTTPServer(('127.0.0.1', 0), StatusHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1365,'height':900})
            page.add_init_script('AbortSignal.any = undefined;')
            if node:
                page.add_init_script("""
                    localStorage.setItem('minimax-compute-node-enabled-v1', 'true');
                    localStorage.setItem('minimax-compute-node-v1', location.origin);
                    localStorage.setItem('minimax-active-generation-engine', 'local');
                """)
            errors, requests = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route('**/api/**', lambda route: api_fixture(route, requests, []))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function("typeof window.__refreshOverview==='function'")
            page.evaluate('window.__serviceRunning=true')
            page.evaluate('window.__refreshOverview({force:true})')
            page.locator('.dock [data-target="overview"]').click()
            expect(page.locator('.hero-status strong')).to_have_text('节点 H3 已就绪' if node else 'minimaxH3服务已就绪')
            if node:
                assert any('/api/node-info' in url for url in requests)
            page.locator('.dock [data-target="works"]').click()
            expect(page.locator('.works-status')).to_contain_text('还没有作品')
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
