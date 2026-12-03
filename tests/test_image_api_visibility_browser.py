"""实际 API 路由到图片最近创作、混合作品页的隔离端到端验收。"""
import io
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import app.image_studio as image_module
import app.library as library_module
import app.server as server_module
from app.image_studio import ImageStudio
from app.job_store import JobStore
from app.jobs import JobManager
from app.library import WorkLibrary
from app.qwen_workflow import CLIP, MODEL, VAE, comfy_prompt
from tests.test_image_studio_viewer_browser import Handler as StaticHandler
from tests.test_image_studio_viewer_browser import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/qwen-api-validation'


@pytest.mark.parametrize('endpoint', ['generations', 'edits'])
def test_external_api_job_appears_while_running_then_in_both_galleries(tmp_path, monkeypatch, endpoint):
    monkeypatch.setattr(image_module, 'OUTPUT_DIR', tmp_path)
    monkeypatch.setattr(image_module, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(library_module, 'WEB_OUTPUT_DIR', tmp_path / 'videos')
    monkeypatch.setattr(library_module, 'WORK_LIBRARY_FILE', tmp_path / 'works.json')
    info = {node['class_type']: {} for node in comfy_prompt('probe', 512, 512, 1, 1, []).values()}
    for node, field, model in [('UnetLoaderGGUF', 'unet_name', MODEL), ('CLIPLoader', 'clip_name', CLIP), ('VAELoader', 'vae_name', VAE)]:
        info[node] = {'input': {'required': {field: [[model]]}}}
    comfy = Mock(base_url='http://127.0.0.1:8190')
    comfy._get_json.return_value = info
    studio = ImageStudio(comfy, tmp_path / 'images')
    entered, release = threading.Event(), threading.Event()
    output = io.BytesIO()
    Image.new('RGB', (512, 512), '#4c8978').save(output, format='PNG')
    raw = output.getvalue()

    def execute(*_args):
        entered.set()
        assert release.wait(20), '验收没有释放模拟推理'
        return raw

    studio.execute = execute
    studio.upload = Mock(return_value='reference.png')
    monkeypatch.setattr(image_module, 'ImageStudio', lambda _: studio)
    api = FastAPI()
    image_module.install_routes(api, SimpleNamespace(_comfy=comfy))
    manager = JobManager(store=JobStore(tmp_path / 'video-jobs.sqlite3'), library=WorkLibrary(), migrate_legacy=False)
    monkeypatch.setattr(server_module, 'jobs', manager)
    monkeypatch.setattr(server_module, 'image_studio', studio)
    api.add_api_route('/api/works/page', server_module.works_page)
    client = TestClient(api)

    class Handler(StaticHandler):
        def forward(self):
            length = int(self.headers.get('Content-Length', 0))
            response = client.request(self.command, self.path, content=self.rfile.read(length) if length else None,
                                      headers={'Content-Type': self.headers.get('Content-Type', 'application/json')})
            self.send_response(response.status_code)
            self.send_header('Content-Type', response.headers.get('Content-Type', 'application/json'))
            self.end_headers()
            self.wfile.write(response.content)

        def do_GET(self):
            if urlparse(self.path).path.startswith(('/api/', '/v1/')):
                return self.forward()
            return super().do_GET()

        def do_POST(self):
            return self.forward()

    http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{http.server_port}'
    prompt = f'来自外部 {endpoint} API 的图片'
    try:
        with sync_playwright() as pw, ThreadPoolExecutor(max_workers=1) as caller:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(base + '/image-studio/')
            if endpoint == 'generations':
                pending = caller.submit(client.post, '/v1/images/generations',
                                        json={'prompt': prompt, 'model': 'qwen-image-2.1', 'size': '512x512', 'steps': 4, 'seed': 0, 'n': 2, 'response_format': 'b64_json'})
            else:
                pending = caller.submit(client.post, '/v1/images/edits',
                                        files={'image[]': ('reference.png', raw, 'image/png')},
                                        data={'prompt': prompt, 'size': '512x512', 'steps': 4, 'seed': 0, 'n': 2})
            assert entered.wait(5)
            job = studio.list('jobs')[0]
            expect(page.locator(f'#gallery [data-job-id="{job["id"]}"]')).to_be_visible(timeout=6000)
            assert not pending.done()
            OUT.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(OUT / f'{endpoint}-running.png'))
            release.set()
            response = pending.result(timeout=10)
            assert response.status_code == 200, response.text
            assert response.json()['job_id'] == job['id']
            images = studio.get('jobs', job['id'])['images']
            for image in images:
                expect(page.locator(f'#gallery [data-image-id="{image["id"]}"]')).to_be_visible(timeout=6000)
            expect(page.locator(f'#gallery [data-job-id="{job["id"]}"]')).to_have_count(0)
            page.screenshot(path=str(OUT / f'{endpoint}-recent.png'))
            page.goto(base + '/desktop/index.html')
            page.locator('.dock [data-target="works"]').click()
            expect(page.locator('.work-card')).to_have_count(2)
            page.get_by_role("combobox", name="作品类型筛选").select_option("image")
            for image in images:
                expect(page.locator(f'.work-card[data-work-id="{image["id"]}"]')).to_be_visible()
            page.get_by_role("combobox", name="作品类型筛选").select_option("video")
            expect(page.locator('.work-card')).to_have_count(0)
            page.get_by_role("combobox", name="作品类型筛选").select_option("all")
            expect(page.locator('.work-card')).to_have_count(2)
            page.screenshot(path=str(OUT / f'{endpoint}-works.png'))
            assert not errors, errors
            browser.close()
    finally:
        release.set()
        http.shutdown()
        http.server_close()
        studio.executor.shutdown(wait=True)
        manager._executor.shutdown(wait=True)
        client.close()
