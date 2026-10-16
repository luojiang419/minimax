"""通过正式 FastAPI 静态路由验证克隆页启动，不替换模块或注入页面状态。"""

import socket
import sys
import threading
from pathlib import Path

import uvicorn
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))

from playwright.sync_api import expect, sync_playwright

from app.server import app


def test_shared_eta_route():
    with TestClient(app) as client:
        response = client.get('/generation-eta.js')
        assert response.status_code == 200
        assert 'javascript' in response.headers['content-type']
        assert response.content == (ROOT / 'web/generation-eta.js').read_bytes()


def test_clone_initialization_through_production_routes():
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    base = f'http://127.0.0.1:{listener.getsockname()[1]}'
    server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
    thread.start()
    out = ROOT / 'outputs/clone-initialization-validation'
    out.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            for surface in ('standalone', 'embedded', 'assets'):
                page = browser.new_page(viewport={'width': 1440, 'height': 900})
                errors, failed_scripts, uploads, polls, submissions = [], [], [], [], []
                page.on('pageerror', lambda error, errors=errors: errors.append(str(error)))
                page.on('response', lambda response, failed_scripts=failed_scripts: failed_scripts.append(response.url)
                        if response.status >= 400 and '.js' in response.url else None)
                task = {'id': 'route-regression', 'kind': 'generate', 'status': 'running',
                        'percent': 25, 'message': '路由回归测试', 'phase': 'h3',
                        'request': {'source_name': '历史参考视频.mp4', 'reference_mode': 'prompt_video'}}

                def api(route, *, task=task, polls=polls, uploads=uploads, submissions=submissions):
                    path = route.request.url.split('?')[0]
                    if path.endswith('/config'):
                        route.fulfill(json={'resolutions': ['0.2MP 16:9 - 608x352'],
                                            'settings': {'depth_mode': 'portrait', 'depth_model': 'small',
                                                         'upscale': False, 'steps': 20, 'seed': ''}, 'models': {}})
                    elif path.endswith('/assets') and route.request.method == 'POST':
                        body = route.request.post_data_buffer
                        kind = 'video' if b'name="kind"\r\n\r\nvideo' in body else 'image'
                        uploads.append(kind)
                        route.fulfill(json={'id': f'test-{kind}', 'name': f'reference.{"mp4" if kind == "video" else "png"}',
                                            'url': '/test-reference.png'})
                    elif path.endswith('/tasks/generate'):
                        submissions.append(route.request.post_data_json)
                        if len(submissions) == 1:
                            route.fulfill(status=503, json={'detail': '模拟提交失败'})
                        else:
                            route.fulfill(json={'id': 'draft-submitted', 'kind': 'generate', 'status': 'queued'})
                    elif path.endswith('/tasks'):
                        polls.append(True)
                        route.fulfill(json={'items': [task.copy()], 'paused': False})
                    elif '/tasks/' in path:
                        route.fulfill(json=task)
                    else:
                        route.fulfill(json={})

                page.route('**/api/clone/**', api)
                page.route('**/test-reference.png', lambda route: route.fulfill(
                    path=str(ROOT / 'prototypes/clone-center/assets/reference-example.jpg'), content_type='image/jpeg'))
                if surface == 'embedded':
                    page.route('**/test-clone-host', lambda route: route.fulfill(
                        content_type='text/html', body='<style>body{margin:0}iframe{width:100vw;height:100vh;border:0}</style><iframe src="/clone-center/index.html"></iframe>'))
                    page.goto(base + '/test-clone-host')
                    frame = page.frames[1]
                else:
                    page.goto(base + ('/assets/clone-center/index.html' if surface == 'assets' else '/clone-center/index.html'))
                    frame = page.main_frame
                expect(frame.locator('#queueCount')).to_have_text('1', timeout=10000)
                expect(frame.locator('#queuePanel')).to_be_visible()
                assert frame.evaluate('typeof GenerationEta.render') == 'function'
                assert not failed_scripts, failed_scripts
                with page.expect_file_chooser() as chooser:
                    frame.locator('#uploadVideo').click()
                chooser.value.set_files(str(ROOT / 'prototypes/clone-center/assets/sample.mp4'))
                expect(frame.locator('#filename')).to_contain_text('sample.mp4')
                expect(frame.locator('#peopleMode')).to_be_enabled()
                expect(frame.locator('#modeDialog')).to_be_visible()
                frame.locator('#multi').click()
                with page.expect_file_chooser() as chooser:
                    frame.locator('[data-upload="0"]').click()
                chooser.value.set_files(str(ROOT / 'prototypes/clone-center/assets/reference-example.jpg'))
                expect(frame.locator('.slotimages .thumb')).to_have_count(1)
                expect(frame.locator('#generate')).to_be_disabled()
                expect(frame.locator('#generateHint')).to_contain_text('人物 2 尚未添加参考图')
                frame.locator('#supplement').fill('保留白色羽毛与原片背景')
                frame.locator('#supplementTarget').select_option('subject:1:1')
                frame.locator('#outTime').fill('2.0')
                frame.locator('#outTime').press('Tab')
                expect(frame.locator('#supplement')).to_have_value('保留白色羽毛与原片背景')
                expect(frame.locator('#supplementTarget')).to_have_value('subject:1:1')
                page.screenshot(path=str(out / f'{surface}-missing-person.png'))
                page.set_viewport_size({'width': 390, 'height': 844})
                frame.locator('[data-clone-mobile-target="workspace"]').click()
                frame.locator('#assetsToggle').click()
                expect(frame.locator('#generateHint')).to_be_visible()
                expect(frame.locator('#completePerson')).to_be_visible()
                expect(frame.locator('#generate')).to_be_visible()
                assert frame.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.screenshot(path=str(out / f'{surface}-missing-person-mobile.png'))
                page.set_viewport_size({'width': 1440, 'height': 900})
                frame.locator('#completePerson').click()
                expect(frame.locator('#activePerson')).to_have_value('1')
                with page.expect_file_chooser() as chooser:
                    frame.locator('[data-upload="1"]').click()
                chooser.value.set_files(str(ROOT / 'prototypes/clone-center/assets/reference-example.jpg'))
                expect(frame.locator('#generate')).to_be_enabled()
                expect(frame.locator('#generateHint')).to_be_hidden()
                frame.locator('#generate').click()
                expect(frame.locator('#toast')).to_have_text('模拟提交失败')
                expect(frame.locator('#supplement')).to_have_value('保留白色羽毛与原片背景')
                frame.locator('#generate').click()
                expect(frame.locator('#supplement')).to_have_value('')
                assert len(submissions) == 2
                assert submissions[0] == submissions[1]
                assert submissions[1]['reference_mode'] == 'prompt_video'
                assert submissions[1]['end'] == 2.0
                assert len(submissions[1]['people']) == 2
                assert submissions[1]['supplement'] == {
                    'text': '保留白色羽毛与原片背景',
                    'target': {'kind': 'subject', 'subject_index': 1, 'track_id': 1},
                }
                frame.locator('#personCount').select_option('1')
                expect(frame.locator('#generate')).to_be_enabled()
                task.update(percent=68, message='任务进度已更新')
                expect(frame.locator('#queue .job progress')).to_have_attribute('value', '68', timeout=10000)
                assert len(polls) >= 2
                assert uploads == ['video', 'image', 'image'], uploads
                assert not errors, errors
                page.screenshot(path=str(out / f'{surface}.png'))
                page.close()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()


if __name__ == '__main__':
    test_shared_eta_route()
    test_clone_initialization_through_production_routes()
    print('真实 FastAPI 路由下独立、嵌入和 assets 三入口素材导入与任务轮询通过')
