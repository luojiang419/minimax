"""Browser smoke test for routing the desktop workspace to a real node API."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
import socket
import sys
import time

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright
from tests.test_cloud_h3_browser import BRIDGE
from app import server as node_server


class DesktopHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'desktop-workbench/src'), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path in ('/', '/index.html'):
            html = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
            content = html.replace('<head>', '<head>' + BRIDGE, 1).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        else:
            super().do_GET()


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def test_node_mode_browser():
    desktop = ThreadingHTTPServer(('127.0.0.1', 0), DesktopHandler)
    Thread(target=desktop.serve_forever, daemon=True).start()
    port = free_port()
    node = uvicorn.Server(uvicorn.Config(node_server.app, host='127.0.0.1', port=port, log_level='error', lifespan='off'))
    thread = Thread(target=node.run, daemon=True)
    thread.start()
    for _ in range(50):
        if node.started:
            break
        time.sleep(.1)
    assert node.started
    try:
        with patch.object(node_server.jobs, 'status_summary', return_value={'ready': True, 'h3_nodes': {'ok': True}, 'queue': {'queued_count': 0, 'running_count': 0}, 'works_count': 0}), patch.object(node_server, '_system_resources', return_value={'gpu': [], 'memory': {'used_gb': 1, 'total_gb': 16}}):
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel='msedge', headless=True)
                page = browser.new_page(viewport={'width': 1365, 'height': 900})
                errors = []
                dialogs = []
                submissions = []
                clone_settings = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                def dismiss_dialog(dialog):
                    dialogs.append(dialog.message)
                    dialog.dismiss()
                page.on('dialog', dismiss_dialog)
                def allow_test_origin(route):
                    headers = {'access-control-allow-origin': f'http://127.0.0.1:{desktop.server_port}',
                               'access-control-allow-methods': 'GET,POST,DELETE,OPTIONS',
                               'access-control-allow-headers': '*'}
                    if route.request.method == 'OPTIONS':
                        route.fulfill(status=204, headers=headers)
                    elif route.request.url.endswith('/api/preflight'):
                        route.fulfill(json={'ok': False, 'summary': '当前资源有轻微风险，继续生成通常可行但可能比平时更慢'}, headers=headers)
                    elif route.request.url.endswith('/api/generate-upload'):
                        submissions.append(route.request.url)
                        route.fulfill(json={'id': 'node-job-001', 'status': 'queued'}, headers=headers)
                    elif route.request.url.endswith('/api/clone/config'):
                        response = route.fetch()
                        config = response.json()
                        config['settings']['depth_mode'] = 'professional'
                        route.fulfill(json=config, headers={**response.headers, **headers})
                    elif route.request.url.endswith('/api/clone/settings') and route.request.method == 'POST':
                        clone_settings.append(route.request.post_data_json)
                        route.fulfill(json={'ok': True}, headers=headers)
                    else:
                        response = route.fetch()
                        route.fulfill(response=response, headers={**response.headers, **headers})
                page.route(f'http://127.0.0.1:{port}/api/**', allow_test_origin)
                page.goto(f'http://127.0.0.1:{desktop.server_port}')
                page.locator('.dock [data-target="settings"]').click()
                page.locator('[data-setting="generation"]').click()
                page.locator('.performance-engine').select_option('node')
                page.locator('.compute-node-dialog-address').fill(f'127.0.0.1:{port}')
                page.locator('.compute-node-dialog-confirm').click()
                page.wait_for_function("document.querySelector('.compute-node-state').textContent.includes('使用中')")
                assert page.locator('[data-run-mode="node"]').get_attribute('aria-pressed') == 'true'
                assert page.locator('.titlebar .status').count() == 0
                assert page.locator('.platform-run-switch').is_visible()
                assert page.evaluate("""() => {
                  const brand = document.querySelector('.titlebar .brand').getBoundingClientRect();
                  const switcher = document.querySelector('.platform-run-switch').getBoundingClientRect();
                  return brand.right <= switcher.left;
                }""")
                (ROOT / '.tmp').mkdir(exist_ok=True)
                page.screenshot(path=str(ROOT / '.tmp/compute-node-overview.png'))
                page.set_viewport_size({'width': 560, 'height': 820})
                assert page.evaluate("""() => {
                  const brand = document.querySelector('.titlebar .brand').getBoundingClientRect();
                  const switcher = document.querySelector('.platform-run-switch').getBoundingClientRect();
                  return brand.right <= switcher.left;
                }""")
                page.screenshot(path=str(ROOT / '.tmp/compute-node-narrow.png'))
                page.set_viewport_size({'width': 1365, 'height': 900})
                page.locator('.dock [data-target="workbench"]').click()
                assert page.locator('.platform-run-switch').is_visible()
                assert page.evaluate("document.querySelector('.titlebar').contains(document.querySelector('.platform-run-switch'))")
                page.locator('.reference-editor').fill('integrated_multimodal_description:\n[Shot 1] A cat runs along the beach.\noverall_soundscape:\nWaves and footsteps.\nnon_diegetic_music:\nN/A')
                with page.expect_response(f'http://127.0.0.1:{port}/api/generate-upload'):
                    page.locator('.generate').click()
                assert submissions == [f'http://127.0.0.1:{port}/api/generate-upload']
                assert not dialogs, dialogs
                page.locator('.dock [data-target="clone"]').click()
                assert page.locator('.platform-run-switch').is_visible()
                assert page.locator('.titlebar').is_visible()
                page.wait_for_function(f"new URL(document.querySelector('.clone-center-frame').src).searchParams.get('apiBase') === 'http://127.0.0.1:{port}'")
                page.frame_locator('.clone-center-frame').locator('#queuePanel').wait_for()
                clone = page.frame_locator('.clone-center-frame')
                assert clone.locator('#depthMode').input_value() == 'professional'
                assert clone.locator('#personMask').is_enabled()
                with page.expect_response(lambda response: response.url.endswith('/api/clone/settings') and response.request.method == 'POST'):
                    # 材料工作流默认隐藏旧深度控件；仍验证设置请求发送到当前节点。
                    clone.locator('#personMask').evaluate("el=>{el.checked=true;el.dispatchEvent(new Event('change',{bubbles:true}));}")
                assert clone.locator('#depthMode').input_value() == 'portrait'
                assert clone_settings and clone_settings[-1]['depth_mode'] == 'portrait'
                page.screenshot(path=str(ROOT / '.tmp/compute-node-clone.png'))
                page.locator('.dock [data-target="works"]').click()
                assert page.locator('.platform-run-switch').is_hidden()
                page.locator('.dock [data-target="settings"]').click()
                assert page.locator('.platform-run-switch').is_hidden()
                page.wait_for_function("document.querySelector('.works-grid').getAttribute('aria-busy') === 'false'")
                assert 'start_service' not in page.evaluate('window.__commands')
                assert not errors, errors
                page.unroute_all(behavior='ignoreErrors')
                browser.close()
    finally:
        node.should_exit = True
        thread.join(timeout=5)
        desktop.shutdown()


if __name__ == '__main__':
    test_node_mode_browser()
