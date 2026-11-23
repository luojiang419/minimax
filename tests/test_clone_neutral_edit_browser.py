"""真实页面将事故同形的旧动物任务迁入素材编辑器，不沿用旧 Subject 2 限制。"""

import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright

from app.clone_materials import compile_material_template


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'web'), **kwargs)

    def log_message(self, *_args):
        pass


def test_legacy_duck_task_regenerates_through_material_request():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    instruction = '将画面里的两只小鸡换成图片里的两只鸭子'
    legacy = {'id': 'legacy-ducks', 'kind': 'generate', 'status': 'done', 'request': {
        'reference_mode': 'prompt_video', 'source_id': 'source', 'start': 0, 'end': 4,
        'auto_prompt': True, 'compiled_snapshot': True, 'steps': 20, 'upscale': False,
        'prompt': 'old compiled human garment template',
        'preservation': {'targets':[{'box':[0,0,1,1]}]},
        'people': [{'position': 'left', 'track_id': 1, 'images': ['duck-left']},
                   {'position': 'right', 'track_id': 2, 'images': ['duck-right']}],
        'supplement': {'text': instruction, 'target': {'kind': 'subject', 'subject_index': 2, 'track_id': 2}}}}
    compiled, submissions, errors = [], [], []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            page.on('pageerror', lambda error: errors.append(str(error)))

            def api(route):
                path = route.request.url.split('?')[0]
                if path.endswith('/config'):
                    route.fulfill(json={'resolutions': ['0.2MP 4:3 - 512x384'],
                        'settings': {'steps': 20, 'upscale': False}, 'models': {}})
                elif path.endswith('/tasks'):
                    route.fulfill(json={'items': [legacy], 'paused': False})
                elif path.endswith('/media'):
                    video = '/source/' in path
                    route.fulfill(path=str(ROOT / 'prototypes/clone-center/assets' /
                        ('sample.mp4' if video else 'reference-example.jpg')),
                        content_type='video/mp4' if video else 'image/jpeg')
                elif '/assets/' in path:
                    aid = path.rsplit('/', 1)[-1]
                    route.fulfill(json={'id': aid, 'name': 'source.mp4' if aid == 'source' else 'duck.png',
                        'kind': 'video' if aid == 'source' else 'image',
                        'url': f'/api/clone/assets/{aid}/media'})
                elif path.endswith('/compile-prompt'):
                    body = route.request.post_data_json
                    compiled.append(body)
                    manifest = [{'kind':'Video','tag':'<Video 1>','number':1},
                                *[{'kind':'Picture','tag':f'<Picture {i}>','number':i} for i in range(1,3)]]
                    route.fulfill(json=compile_material_template(body,manifest))
                elif path.endswith('/tasks/generate'):
                    submissions.append(route.request.post_data_json)
                    route.fulfill(json={'id': 'regenerated', 'kind': 'generate', 'status': 'queued'})
                else:
                    route.fulfill(json={})

            page.route('**/api/clone/**', api)
            page.route('**/api/status', lambda route: route.fulfill(json={'ready': True}))
            page.goto(f'http://127.0.0.1:{server.server_port}/clone-center/index.html')
            expect(page.locator('#queueCount')).to_have_text('1')
            page.locator('.job-menu-trigger').click()
            page.get_by_role('menuitem', name='重新生成', exact=True).click()
            expect(page.locator('#supplement')).to_have_value(instruction)
            expect(page.locator('.material-card')).to_have_count(3)
            expect(page.locator('#supplementTarget')).to_be_hidden()
            expect(page.locator('#configurePreservation')).to_have_count(0)
            expect(page.locator('#preserveDialog')).to_have_count(0)
            expect(page.locator('#generate')).to_be_enabled()
            # 同时覆盖中文素材别名的规范化；原文必须单独保存。
            original = '将视频1里的两只小鸡换成图片1和图片2里的白鸭，保持沙发场景。'
            page.locator('#supplement-editor').fill(original)
            page.locator('#generate').click()
            expect(page.locator('#toast')).to_contain_text('已提交')
            assert len(compiled) == len(submissions) == 1
            request = submissions[0]
            assert request['input_mode'] == 'materials'
            assert request['reference_images'] == ['duck-left', 'duck-right']
            assert request['user_prompt'] == original
            assert '<Video 1>' in request['prompt']
            assert '<Picture 1>' in request['prompt'] and '<Picture 2>' in request['prompt']
            assert 'people' not in request and 'supplement' not in request
            assert request['optimizer']['source'] == 'template'
            assert 'garment' not in request['prompt']
            assert 'preservation' not in request and 'preservation_settings' not in request
            assert 'retry_of' not in request and 'compiled_snapshot' not in request
            assert not errors, errors
            out = ROOT / 'outputs/clone-intent-validation'
            out.mkdir(exist_ok=True)
            page.screenshot(path=str(out / 'legacy-ducks-material-editor.png'))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
