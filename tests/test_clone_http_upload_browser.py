"""以真实非安全 HTTP 来源验收克隆 iframe 素材导入及云端桥接。"""

import base64
import json
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright  # noqa: E402


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'web'), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if urlsplit(self.path).path != '/parent':
            return super().do_GET()
        html = '''<!doctype html><style>body{margin:0}iframe{width:100vw;height:100vh;border:0}</style>
          <iframe src="/clone-center/"></iframe><script>
          window.submissions=[]; window.checks=[];
          const frame=document.querySelector('iframe');
          frame.onload=()=>frame.contentWindow.postMessage({type:'cloud-h3-state',engine:'platform_h3',
            apiBase:location.origin,serviceCheck:true,materialInput:'v1',backgroundSubmission:'v1',jobs:[]},'*');
          addEventListener('message',event=>{
            const data=event.data;
            if(data.type==='generation-service-check') {
              checks.push(data.nonce);
              frame.contentWindow.postMessage({type:'generation-service-result',nonce:data.nonce,
                allowed:true,apiBase:location.origin},'*');
            }
            if(data.type==='clone-cloud-submit') {
              submissions.push(data);
              frame.contentWindow.postMessage({type:'clone-cloud-submit-result',nonce:data.nonce,taskId:'test-cloud'},'*');
            }
          });</script>'''
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(html.encode())


@pytest.mark.parametrize('hostname,secure', [('clone-client.test', False), ('127.0.0.1', True)])
def test_http_iframe_uploads_references_and_submits_cloud_request(hostname, secure):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    uploads = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True, args=[
                '--host-resolver-rules=MAP clone-client.test 127.0.0.1', '--no-proxy-server'])
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def api(route):
                path = urlsplit(route.request.url).path
                if path.endswith('/config'):
                    route.fulfill(json={'resolutions': ['0.2MP 16:9 - 608x352'],
                        'settings': {'steps': 20, 'seed': '', 'upscale': False}, 'models': {}})
                elif path.endswith('/assets'):
                    body = route.request.post_data_buffer
                    kind = 'video' if b'name="kind"\r\n\r\nvideo' in body else 'image'
                    uploads.append(kind)
                    route.fulfill(json={'id': f'{kind}-{len(uploads)}'})
                else:
                    route.fulfill(json={'items': [], 'paused': False})

            page.route('**/api/clone/**', api)
            page.goto(f'http://{hostname}:{server.server_port}/parent')
            frame = page.frame_locator('iframe')
            expect(frame.locator('#addMaterials')).to_be_visible()
            assert page.evaluate('({secure:isSecureContext,uuid:typeof crypto.randomUUID})') == {
                'secure': secure, 'uuid': 'function' if secure else 'undefined'}
            frame.locator('#videoFile').set_input_files(str(ROOT / 'prototypes/clone-center/assets/sample.mp4'))
            expect(frame.locator('#sourceReference')).to_contain_text('V1')
            frame.locator('#supplement').fill('将 <Video 1> 中的主体替换为 <Picture 2>，保留 <Picture 1> 的颜色')
            # 必须点击真实入口并完成文件选择，不能只注入 state 绕过上传路径。
            image = {'name': 'reference.png', 'mimeType': 'image/png',
                'buffer': base64.b64decode(
                    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a5xkAAAAASUVORK5CYII=')}
            with page.expect_file_chooser() as chooser:
                frame.locator('#addMaterials').click()
            chooser.value.set_files([image, image])
            expect(frame.locator('#materialSlots .material-card')).to_have_count(2)
            expect(frame.locator('#assetCount')).to_have_text('2 / 9 张')
            expect(frame.locator('#generate')).to_be_enabled()
            ids = frame.locator('[data-material-id]').evaluate_all('items=>items.map(item=>item.dataset.materialId)')
            assert len(set(ids)) == 2
            frame.get_by_role('button', name='前移 P2', exact=True).click()
            expect(frame.locator('#supplement')).to_have_value(
                '将 <Video 1> 中的主体替换为 <Picture 1>，保留 <Picture 2> 的颜色')
            frame.locator('#generate').click()
            page.wait_for_function('submissions.length===1')
            sent = page.evaluate('submissions[0]')
            assert sent['request']['source_id'] == 'video-1'
            assert sent['request']['reference_images'] == ['image-3', 'image-2']
            assert sent['request']['input_mode'] == 'materials'
            assert page.evaluate('checks.length') == 1
            assert uploads == ['video', 'image', 'image']
            assert not errors, json.dumps(errors, ensure_ascii=False)
            output = ROOT / 'outputs/clone-http-upload-validation'
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / f'{hostname}.png'))
            (output / f'{hostname}.json').write_text(json.dumps({
                'origin': page.url, 'secure': secure, 'uploads': uploads, 'material_ids': ids,
                'submission': sent, 'service_checks': page.evaluate('checks'), 'errors': errors,
            }, ensure_ascii=False, indent=2), encoding='utf-8')
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
