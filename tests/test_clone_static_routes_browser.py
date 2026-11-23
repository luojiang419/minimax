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

from app.clone_materials import compile_material_template
from app.server import app


def test_shared_eta_route():
    with TestClient(app) as client:
        response = client.get('/generation-eta.js')
        assert response.status_code == 200
        assert 'javascript' in response.headers['content-type']
        assert response.content == (ROOT / 'web/generation-eta.js').read_bytes()
        service = client.get('/generation-service.js')
        assert service.status_code == 200
        assert service.content == (ROOT / 'web/generation-service.js').read_bytes()
        endpoint = client.get('/service-endpoint.js')
        assert endpoint.status_code == 200
        assert 'javascript' in endpoint.headers['content-type']
        assert endpoint.content == (ROOT / 'web/service-endpoint.js').read_bytes()
        assert 'must-revalidate' in endpoint.headers['cache-control']


def test_reference_assets_through_production_routes():
    client=TestClient(app)
    for path in ('/assets/studio/shot-detection.js','/assets/studio/shot-model.js','/assets/studio/shot-model-worker.js','/assets/studio/interval-timeline.js','/clone-center/vendor/mediabunny.js','/assets/clone-center/vendor/mediabunny.js','/clone-center/vendor/ort/ort.wasm.min.mjs','/assets/clone-center/vendor/ort/ort-wasm-simd-threaded.mjs'):
        response=client.get(path)
        assert response.status_code==200,path
    for filename in ('interval-editor.js','interval-editor.css','references.js','interval-plan.js','interval-submission.js','shot-detection.js','shot-model.js','shot-model-worker.js','shot-model-manifest.js','interval-timeline.js','submission-queue.js','media-upload.js'):
        response=client.get(f'/{filename}')
        assert response.status_code==200,filename
        expected=ROOT/'desktop-workbench/src'/filename
        assert response.content.replace(b'\r\n',b'\n')==expected.read_bytes().replace(b'\r\n',b'\n')
    for surface in ('clone-center','image-studio','assets/studio','assets/clone-center','assets/image-studio'):
        for filename in ('references.js','references.css'):
            response=client.get(f'/{surface}/{filename}')
            assert response.status_code==200,(surface,filename)
            expected=ROOT/'desktop-workbench/src'/filename
            assert response.content.replace(b'\r\n',b'\n')==expected.read_bytes().replace(b'\r\n',b'\n')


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
                prompts, compilation_error = [], []
                page.on('pageerror', lambda error, errors=errors: errors.append(str(error)))
                page.on('response', lambda response, failed_scripts=failed_scripts: failed_scripts.append(response.url)
                        if response.status >= 400 and '.js' in response.url else None)
                task = {'id': 'route-regression', 'kind': 'generate', 'status': 'running',
                        'percent': 25, 'message': '路由回归测试', 'phase': 'h3',
                        'request': {'source_name': '历史参考视频.mp4', 'reference_mode': 'prompt_video'}}

                def api(route, *, task=task, polls=polls, uploads=uploads, submissions=submissions, surface=surface,
                        prompts=prompts, compilation_error=compilation_error):
                    path = route.request.url.split('?')[0]
                    if path.endswith('/config'):
                        route.fulfill(json={'resolutions': ['0.2MP 16:9 - 608x352'],
                                            'settings': {'depth_mode': 'portrait', 'depth_model': 'small',
                                                         'upscale': False, 'steps': 20, 'seed': ''}, 'models': {}})
                    elif path.endswith('/assets') and route.request.method == 'POST':
                        body = route.request.post_data_buffer
                        kind = 'video' if b'name="kind"\r\n\r\nvideo' in body else 'image'
                        uploads.append(kind)
                        route.fulfill(json={'id': f'test-{kind}-{len(uploads)}', 'name': f'reference.{"mp4" if kind == "video" else "png"}',
                                            'url': '/test-reference.png'})
                    elif path.endswith('/compile-prompt'):
                        if compilation_error:
                            route.fulfill(status=400,json={'detail':'AI 助手暂不可用，未使用默认模板'})
                            return
                        body = route.request.post_data_json
                        assisted = surface == 'assets'
                        result = {'prompt':body['prompt']+'\nPreserve the source camera.',
                                  'manifest':[],'optimizer':{'source':'assistant','name':'测试助手'}} if assisted else compile_material_template(body,[
                                      {'kind':'Video','tag':'<Video 1>','number':1}, {'kind':'Picture','tag':'<Picture 1>','number':1}])
                        prompts.append(result['prompt'])
                        route.fulfill(json=result)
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
                expect(frame.locator('#peopleMode')).to_be_hidden()
                expect(frame.locator('#modeDialog')).to_be_hidden()
                expect(frame.locator('#personCount')).to_be_hidden()
                expect(frame.locator('#supplementTarget')).to_be_hidden()
                with page.expect_file_chooser() as chooser:
                    frame.locator('#addMaterials').click()
                chooser.value.set_files(str(ROOT / 'prototypes/clone-center/assets/reference-example.jpg'))
                expect(frame.locator('.material-card')).to_have_count(2)
                expect(frame.locator('#materialSlots .material-card')).to_have_count(1)
                expect(frame.locator('#sourceReference .material-reference')).to_be_in_viewport(ratio=1)
                for control in frame.locator('#materialSlots img, #materialSlots button').all():
                    expect(control).to_be_in_viewport(ratio=1)
                expect(frame.locator('#generate')).to_be_disabled()
                frame.locator('#sourceReference .material-reference').click()
                expect(frame.locator('#supplement')).to_have_value('<Video 1> ')
                frame.locator('#supplement-editor').fill('@')
                expect(frame.locator('.mention-menu.open [role="option"]')).to_have_count(2)
                frame.locator('.mention-menu [role="option"]').filter(has_text='图片1').click()
                expect(frame.locator('#supplement')).to_have_value('<Picture 1> ')
                frame.locator('#supplement-editor').fill('用 <Picture 1> 替换 <Video 1> 中的鸭子，保留原片背景。')
                original = frame.locator('#supplement').input_value()
                frame.locator('#outTime').fill('2.0')
                frame.locator('#outTime').press('Tab')
                expect(frame.locator('#supplement')).to_have_value(original)
                expect(frame.locator('#generate')).to_be_enabled()
                frame.locator('#lightweightPromptOpen').click()
                expect(frame.locator('#materialOptimizerState')).to_contain_text('测试助手' if surface == 'assets' else '默认克隆模板')
                final_prompt = prompts[-1]
                expect(frame.locator('#lightweightPromptText')).to_have_value(final_prompt)
                frame.locator('#lightweightPromptClose').click()
                expect(frame.locator('#materialOptimizerState')).to_contain_text('测试助手' if surface == 'assets' else '未配置 AI 助手')
                page.screenshot(path=str(out / f'{surface}-materials.png'))
                page.set_viewport_size({'width': 390, 'height': 844})
                frame.locator('[data-clone-mobile-target="workspace"]').click()
                frame.locator('#assetsToggle').click()
                expect(frame.locator('#supplement-editor')).to_be_visible()
                expect(frame.locator('#addMaterials')).to_be_visible()
                expect(frame.locator('#generate')).to_be_visible()
                assert frame.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.screenshot(path=str(out / f'{surface}-materials-mobile.png'))
                page.set_viewport_size({'width': 1440, 'height': 900})
                expect(frame.locator('#generateHint')).to_be_hidden()
                frame.locator('#generate').click()
                expect(frame.locator('#toast')).to_have_text('模拟提交失败')
                expect(frame.locator('#supplement')).to_have_value(original)
                frame.locator('#generate').click()
                expect(frame.locator('#toast')).to_contain_text('已提交')
                expect(frame.locator('#supplement')).to_have_value(original)
                assert len(submissions) == 2
                assert submissions[0] == submissions[1]
                assert submissions[1]['reference_mode'] == 'prompt_video'
                assert submissions[1]['end'] == 2.0
                assert submissions[1]['input_mode'] == 'materials'
                assert submissions[1]['reference_images'] == ['test-image-2']
                assert submissions[1]['prompt'] == final_prompt
                assert submissions[1]['user_prompt'] == original
                assert 'people' not in submissions[1]
                assert 'supplement' not in submissions[1]
                assert 'preservation' not in submissions[1] and 'preservation_settings' not in submissions[1]
                expect(frame.locator('#preserveDialog')).to_have_count(0)
                frame.locator('[data-material-remove]').click()
                assert '[已移除素材：' in frame.locator('#supplement').input_value()
                expect(frame.locator('#generate')).to_be_disabled()
                frame.locator('#supplement-editor').fill('保持 <Video 1> 的动作和构图，改为水彩风格。')
                expect(frame.locator('#generate')).to_be_enabled()
                if surface == 'assets':
                    compilation_error.append(True)
                    frame.locator('#generate').click()
                    expect(frame.locator('#toast')).to_contain_text('AI 助手暂不可用')
                    expect(frame.locator('#materialOptimizerState')).to_contain_text('编译失败')
                    assert len(submissions) == 2
                task.update(percent=68, message='任务进度已更新')
                expect(frame.locator('#queue .job progress')).to_have_attribute('value', '68', timeout=10000)
                assert len(polls) >= 2
                assert uploads == ['video', 'image'], uploads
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
