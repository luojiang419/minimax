"""验证正式 Web/桌面页面勾选超分及提交参数，无真实生成或素材写入。"""
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path.split('?')[0].endswith('/clone-center/app.js'):
            source = ROOT / self.path.split('?')[0].lstrip('/')
            data = (source.read_text(encoding='utf-8') + '\nwindow.__upscale={state,update};').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript; charset=utf-8')
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def test_optional_auto_upscale():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = ROOT / 'outputs/clone-upscale-validation'
    out.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1280, 'height': 720})
            errors, submissions, settings = [], [], []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def api(route):
                path = route.request.url
                if '/config' in path:
                    route.fulfill(json={'settings': {'upscale': False, 'steps': 20, 'seed': '',
                                                    'depth_mode': 'portrait', 'depth_model': 'small'},
                                        'resolutions': ['0.2MP 16:9 - 608x352'], 'models': {}})
                elif path.endswith('/tasks/generate'):
                    submissions.append(route.request.post_data_json)
                    route.fulfill(json={'id': 'submitted', 'kind': 'generate', 'status': 'queued'})
                elif path.endswith('/settings'):
                    settings.append(route.request.post_data_json)
                    route.fulfill(json={})
                else:
                    route.fulfill(json={'items': [], 'paused': False})

            page.route('**/api/clone/**', api)
            for surface in ('web', 'desktop-workbench/src'):
                page.goto(f'http://127.0.0.1:{server.server_port}/{surface}/clone-center/')
                page.wait_for_function('window.__upscale && document.querySelector("#resolution").value')
                expect(page.locator('#referenceMode')).to_have_value('prompt_video')
                page.locator('#parametersToggle').click()
                checkbox = page.locator('#upscale')
                expect(checkbox).to_be_enabled()
                expect(checkbox).not_to_be_checked()
                checkbox.check()
                expect(checkbox).to_be_checked()
                page.locator('#referenceMode').select_option('extracted_depth')
                page.locator('#referenceMode').select_option('prompt_video')
                expect(checkbox).to_be_checked()
                page.evaluate('''()=>{
                    const {state,update}=window.__upscale;
                    Object.assign(state,{sourceId:'source',name:'source.mp4',duration:4,start:0,end:4,
                      mode:'single',people:[{position:'中间',images:[{id:'person'}]}]});update();
                }''')
                page.locator('#generate').click()
                page.wait_for_function('document.querySelector("#generate").disabled===false')
                assert submissions[-1]['upscale'] is True
                assert submissions[-1]['reference_mode'] == 'prompt_video'
                page.screenshot(path=str(out / ('web-checked.png' if surface == 'web' else 'desktop-checked.png')))
                checkbox.uncheck()
                page.locator('#generate').click()
                page.wait_for_function('document.querySelector("#generate").disabled===false')
                assert submissions[-1]['upscale'] is False
                expect(checkbox).not_to_be_checked()
            assert [p['upscale'] for p in submissions] == [True, False, True, False]
            assert any(p['upscale'] for p in settings) and any(not p['upscale'] for p in settings)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    test_optional_auto_upscale()
    print('Web/桌面超分勾选、模式切换、设置保存及四次模拟提交全部通过')
