"""桌面节点模式：真实素材 API、配置初始化及克隆提交，不使用本机服务。"""
import json
import socket
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright

from app.clone_center import CloneManager, install_routes
from tests.test_cloud_h3_browser import BRIDGE


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'desktop-workbench/src'), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if urlsplit(self.path).path != '/':
            return super().do_GET()
        data = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
        data = data.replace('<head>', '<head>' + BRIDGE, 1).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)


@pytest.mark.parametrize('entry', ['saved', 'switch', 'upload_retry'])
def test_node_clone_real_upload_config_and_submission(tmp_path, entry):
    manager = CloneManager(Mock(), lambda value: value, root=tmp_path / 'clone')
    manager.settings_path.write_text(json.dumps({'steps': 37, 'depth_mode': 'professional'}))
    node_app = FastAPI()
    install_routes(node_app, manager.jobs, manager.archive, manager=manager)
    node_app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    node_base = f'http://127.0.0.1:{port}'
    requests, submissions, errors, video_attempts = [], [], [], []

    @node_app.middleware('http')
    async def record(request, call_next):
        requests.append(str(request.url))
        if request.url.path == '/api/clone/assets' and request.method == 'POST':
            body = await request.body()
            if b'name="kind"\r\n\r\nvideo' in body:
                video_attempts.append(body)
                if entry == 'upload_retry' and len(video_attempts) == 1:
                    from fastapi.responses import JSONResponse
                    return JSONResponse({'detail': '节点暂时不可用，请重试'}, status_code=503,
                        headers={'Access-Control-Allow-Origin': '*'})
        payload = await request.json() if '/tasks/generate' in request.url.path and request.method == 'POST' else None
        response = await call_next(request)
        if payload:
            submissions.append((payload, response.status_code))
        return response

    @node_app.get('/api/node-info')
    def info():
        return {'api': 'minimax-compute-node', 'version': 1}

    @node_app.get('/api/{path:path}')
    def other(path):
        return {'ready': True, 'items': [], 'total': 0, 'resolutions': [],
                'queue': {'queued_count': 0, 'running_count': 0}, 'h3_nodes': {'ok': True}}

    node = uvicorn.Server(uvicorn.Config(node_app, host='127.0.0.1', port=port, log_level='error', lifespan='off'))
    node_thread = threading.Thread(target=node.run, daemon=True)
    node_thread.start()
    for _ in range(50):
        if node.started:
            break
        time.sleep(.1)
    assert node.started
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    image = tmp_path / 'reference.png'
    Image.new('RGB', (128, 128), 'blue').save(image)
    try:
        with sync_playwright() as pw, patch.object(manager.executor, 'submit'):
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            page.on('pageerror', lambda error: errors.append(str(error)))
            if entry != 'switch':
                page.add_init_script(f"""localStorage.setItem('minimax-compute-node-v1', {json.dumps(node_base)});
                    localStorage.setItem('minimax-compute-node-enabled-v1', 'true');""")

            local_requests = []
            def reject_local(route):
                local_requests.append(route.request.url)
                route.abort('connectionrefused')
            page.route(f'http://127.0.0.1:{server.server_port}/api/**', reject_local)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            if entry == 'switch':
                page.locator('.dock [data-target="settings"]').click()
                page.locator('[data-setting="generation"]').click()
                page.locator('.performance-engine').select_option('node')
                page.locator('.compute-node-dialog-address').fill(node_base)
                page.locator('.compute-node-dialog-confirm').click()
                expect(page.locator('.compute-node-dialog')).not_to_be_visible()
                expect(page.locator('.compute-node-state')).to_contain_text('使用中')
            local_requests.clear()
            page.locator('.dock [data-target="clone"]').click()
            frame = page.frame_locator('.clone-center-frame')
            expect(frame.locator('#addMaterials')).to_be_visible()
            frame.locator('#videoFile').set_input_files(str(ROOT / 'prototypes/clone-center/assets/sample.mp4'))
            # 导入仅本机预览；生成后才在独立快照中上传，失败从任务菜单重试。
            assert not video_attempts
            frame.locator('#materialFiles').set_input_files(str(image))
            frame.locator('#supplement-editor').fill('将 <Video 1> 的主体改为 <Picture 1> 的蓝色，保持原片动作')
            try:
                expect(frame.locator('#generate')).to_be_enabled()
            except AssertionError:
                print('NODE REQUESTS', requests, 'ERRORS', errors)
                print('HINT', frame.locator('#generateHint').inner_text())
                print('TOAST', frame.locator('#toast').inner_text())
                raise
            expect(frame.locator('#steps')).to_have_value('37')
            expect(frame.locator('#depthMode')).to_have_value('professional')
            frame.locator('#parametersToggle').click()
            frame.locator('#upscale').uncheck()
            frame.locator('#parametersToggle').click()
            frame.locator('#generate').click()
            expect(frame.locator('#queue .job')).to_have_count(1)
            if entry == 'upload_retry':
                expect(frame.locator('#progressTitle')).to_have_text('素材准备失败',timeout=30000)
                expect(frame.locator('#progressDetail')).to_contain_text('节点暂时不可用')
                assert not submissions
                expect(frame.locator('#generate')).to_be_enabled()
                frame.locator('.job-menu-trigger').click()
                frame.get_by_role('menuitem',name='重试准备').click()
            expect(frame.locator('#queue .job:not([data-job-id^="prepare-"])')).to_have_count(1,timeout=30000)
            assert len(submissions) == 1 and submissions[0][1] == 200, submissions
            request = submissions[0][0]
            assert request['steps'] == 37 and request['input_mode'] == 'materials'
            assert request['source_id'] and len(request['reference_images']) == 1
            assets = list((tmp_path / 'clone').glob('*/asset.json'))
            assert len(assets) == 2
            assert any(url == node_base + '/api/clone/config' for url in requests), requests
            assert not local_requests, local_requests
            assert 'start_service' not in page.evaluate('window.__commands')
            out = ROOT / 'outputs/compute-node-clone-validation'
            out.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(out / f'{entry}.png'))
            (out / f'{entry}.json').write_text(json.dumps({'requests': requests,
                'submissions': submissions, 'local_requests': local_requests,
                'video_attempts': len(video_attempts), 'errors': errors}, ensure_ascii=False, indent=2), encoding='utf-8')
            assert not errors, errors
            browser.close()
    finally:
        manager.executor.shutdown(wait=True, cancel_futures=True)
        server.shutdown()
        server.server_close()
        node.should_exit = True
        node_thread.join(timeout=5)
