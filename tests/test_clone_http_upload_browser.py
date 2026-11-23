"""以真实非安全 HTTP 来源验收克隆 iframe 素材导入及云端桥接。"""

import base64
import json
import sys
import threading
from io import BytesIO
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from unittest.mock import Mock
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from app.clone_center import CloneManager, install_routes  # noqa: E402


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
            expect(frame.locator('#sourceReference')).to_contain_text('引用视频1')
            frame.locator('#inTime').fill('1')
            frame.locator('#outTime').fill('3')
            frame.locator('#supplement-editor').fill('将 <Video 1> 中的主体替换为 <Picture 2>，保留 <Picture 1> 的颜色')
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
            # 后台快照按当前排序上传，编号按实际上传顺序产生。
            assert sent['request']['reference_images'] == ['image-2', 'image-3']
            assert (sent['request']['start'],sent['request']['end']) == ((0,2) if secure else (1,3))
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


@pytest.mark.parametrize('failure', ['network', 'http503', 'image400'])
def test_failed_upload_stays_visible_and_retries_against_real_api(tmp_path, failure):
    manager = CloneManager(Mock(), lambda request: request, root=tmp_path)
    app = FastAPI()
    install_routes(app, manager.jobs, manager.archive, manager=manager)
    image = BytesIO()
    Image.new('RGB', (64, 64), 'blue').save(image, format='JPEG')
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    attempts = []
    try:
        with TestClient(app) as client, sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1440,'height':900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def api(route):
                path = urlsplit(route.request.url).path
                if path.endswith('/assets'):
                    attempts.append(route.request.post_data_buffer)
                    if len(attempts) == 1:
                        if failure == 'network':
                            route.abort('connectionrefused')
                        elif failure == 'http503':
                            route.fulfill(status=503, body='<html>Unavailable</html>', content_type='text/html')
                        else:
                            route.fulfill(status=400, json={'detail':'参考图最大20MB'})
                        return
                    response = client.post(path, content=route.request.post_data_buffer,
                        headers={'Content-Type':route.request.headers['content-type']})
                    route.fulfill(status=response.status_code, json=response.json())
                else:
                    route.fulfill(json={'settings':{},'resolutions':[],'models':{},'items':[],'paused':False})

            page.route('**/api/clone/**', api)
            page.goto(f'http://127.0.0.1:{server.server_port}/parent')
            frame = page.frame_locator('iframe')
            frame.locator('#materialFiles').set_input_files({'name':'real.jpg','mimeType':'image/jpeg','buffer':image.getvalue()})
            expect(frame.locator('#materialSlots .material-card')).to_have_count(1)
            expect(frame.locator('#materialUploadError')).to_be_visible()
            expect(frame.get_by_role('button', name='重试上传 P1', exact=True)).to_be_visible()
            assert {'network':'无法连接素材上传服务','http503':'HTTP 503','image400':'参考图最大20MB'}[failure] in frame.locator('#materialUploadError').inner_text()
            frame.locator('#supplement-editor').fill('使用 <Picture 1>')
            frame.get_by_role('button', name='重试上传 P1', exact=True).click()
            expect(frame.locator('#materialUploadError')).to_be_hidden()
            expect(frame.get_by_role('button', name='前移 P1', exact=True)).to_be_visible()
            assert len(attempts) == 2
            assets = list(tmp_path.glob('*/asset.json'))
            assert len(assets) == 1
            metadata = json.loads(assets[0].read_text(encoding='utf-8'))
            assert metadata['kind'] == 'image' and metadata['name'] == 'real.jpg'
            with Image.open(assets[0].parent / metadata['file']) as saved:
                assert saved.format == 'PNG' and saved.size == (64,64)
            expect(frame.locator('#supplement')).to_have_value('使用 <Picture 1>')
            assert not errors, errors
            browser.close()
    finally:
        manager.executor.shutdown(wait=True,cancel_futures=True)
        server.shutdown()
        server.server_close()
