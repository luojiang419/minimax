"""真实HTTP/CORS、视频上传和旧版对比交互；视频由CPU生成，生成器不运行。"""
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import unquote, urlsplit

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright, expect
from app.clone_center import CloneManager, install_routes
from app.clone_depth_runtime import find_tool
from app import openjutsu_center


@pytest.fixture
def live(tmp_path):
    video = tmp_path/'source.mp4'
    subprocess.run([find_tool(ROOT, 'ffmpeg'), '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    'testsrc=size=320x192:rate=24', '-t', '2.5', '-c:v', 'libx264', '-threads', '1',
                    '-pix_fmt', 'yuv420p', str(video)], check=True)
    photo = tmp_path/'photo.png'
    Image.new('RGB', (64, 64), 'blue').save(photo)
    app = FastAPI()
    app.add_middleware(CORSMiddleware, allow_origins=['http://tauri.localhost'],
                       allow_methods=['GET', 'POST', 'DELETE', 'OPTIONS'], allow_headers=['*'])
    clone = CloneManager(Mock(), lambda data: data, root=tmp_path/'assets')
    install_routes(app, clone.jobs, clone.archive, manager=clone)
    manager = clone.openjutsu
    app.mount('/', StaticFiles(directory=ROOT/'desktop-workbench/src', html=True))
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    deadline = time.monotonic()+10
    while not server.started:
        if time.monotonic()>deadline:
            raise RuntimeError('测试HTTP服务启动超时')
        time.sleep(.02)
    try:
        yield f'http://127.0.0.1:{sock.getsockname()[1]}', manager, video, photo
    finally:
        server.should_exit = True
        thread.join(5)
        clone.executor.shutdown(wait=True)
        manager.executor.shutdown(wait=True)
        manager.upscale_executor.shutdown(wait=True)


@pytest.mark.parametrize('same_origin_frame', [False, True])
def test_native_upload_real_http_credentials_and_network_retry(live, same_origin_frame):
    base, manager, video, photo = live
    with sync_playwright() as p:
        # 直接跨域用例单独隔离CORS凭据；同源iframe用例保留浏览器默认本地网络检查。
        browser = p.chromium.launch(channel='msedge', headless=True,
                                    args=[] if same_origin_frame else ['--disable-features=LocalNetworkAccessChecks'])
        page = browser.new_page()

        def resources(route):
            if same_origin_frame:
                html = '<iframe style="width:100%;height:900px;border:0" src="'+base+'/clone-center/index.html"></iframe>'
                route.fulfill(content_type='text/html', body=html)
                return
            file = (ROOT/'desktop-workbench/src'/unquote(urlsplit(route.request.url).path).lstrip('/')).resolve()
            assert file.is_relative_to((ROOT/'desktop-workbench/src').resolve())
            route.fulfill(path=str(file))

        page.route(base+'/native-parent' if same_origin_frame else 'http://tauri.localhost/**', resources)
        page.goto(base+'/native-parent' if same_origin_frame else
                  'http://tauri.localhost/clone-center/index.html?apiBase='+base)
        frame = page.frame_locator('iframe') if same_origin_frame else page
        expect(frame.locator('#model_model')).not_to_have_value('')
        attempts = []

        def upload(route):
            attempts.append(route.request.post_data_buffer)
            if len(attempts)==1:
                route.abort('failed')
            else:
                route.continue_()

        page.route('**/api/clone/assets', upload)
        frame.locator('#videoFile').set_input_files(str(video))
        expect(frame.locator('#retryVideoUpload')).to_be_visible()
        expect(frame.locator('#error')).to_contain_text('上传')
        frame.locator('#retryVideoUpload').click()
        expect(frame.locator('#sourceName')).to_contain_text('source.mp4')
        expect(frame.locator('#retryVideoUpload')).to_be_hidden()
        expect(frame.locator('#error')).to_be_hidden()
        frame.locator('#pictureFile').set_input_files(str(photo))
        expect(frame.locator('.picture')).to_have_count(1)
        assert len(attempts)==3
        browser.close()


def test_double_click_comparison_sync_and_upscale_variants(live, tmp_path):
    import requests
    base, manager, video, photo = live
    assets=[]
    for path, kind in [(video, 'video'), (photo, 'image')]:
        with path.open('rb') as file:
            response=requests.post(base+'/api/clone/assets', data={'kind':kind},files={'file':(path.name,file)})
        response.raise_for_status()
        assets.append(response.json())
    with patch.object(manager.executor, 'submit'):
        task=manager.submit({'source_id':assets[0]['id'],'pictures':[{'id':assets[1]['id']}], 'length':2.5})
    folder=manager.root/task['id']
    folder.mkdir()
    shutil.copy2(video,folder/'result.mp4')
    manager.update(task['id'],status='done',started_at=1000,completed_at=1250,
                   result={'video':f"/api/clone/openjutsu/tasks/{task['id']}/media",'width':320,'height':192,'duration':2.5})
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':800})
        page.goto(base+'/clone-center/index.html')
        card=page.locator('[data-task-id="'+task['id']+'"]')
        expect(card).to_be_visible()
        expect(page.locator('#resultPane')).to_be_visible()
        expect(page.locator('#sourcePane')).to_be_hidden()
        page.locator('#previewSource').click()
        expect(page.locator('#sourcePane')).to_be_visible()
        card.locator('.job-title').dblclick()
        expect(page.locator('#videoCompareDialog')).to_be_visible()
        page.locator('#videoCompareSource').evaluate('(video)=>new Promise(r=>{if(video.readyState>=1)r();else video.addEventListener("loadedmetadata",r,{once:true});})')
        page.locator('#videoCompareResult').evaluate('(video)=>new Promise(r=>{if(video.readyState>=1)r();else video.addEventListener("loadedmetadata",r,{once:true});})')
        page.locator('#videoCompareSeek').fill('500')
        page.locator('#videoCompareSeek').dispatch_event('input')
        assert abs(page.locator('#videoCompareSource').evaluate('(v)=>v.currentTime')-1.25)<.15
        page.locator('[data-compare-mode=wipe]').click()
        expect(page.locator('#videoCompareStage')).to_have_class('video-compare-stage wipe')
        page.locator('#videoComparePlay').click()
        expect(page.locator('#videoComparePlay')).to_have_text('暂停')
        page.locator('#closeVideoCompare').click()
        assert page.locator('#videoCompareSource').evaluate('(video)=>video.paused')
        # 超分使用原工作台入口；这里控制输出以验证异步结果和原片保留。
        enhanced=tmp_path/'upscaled.mp4'
        shutil.copy2(video,enhanced)
        with patch.object(openjutsu_center,'WEB_OUTPUT_DIR',tmp_path), \
             patch.object(manager,'publish_work',return_value='/outputs/original.mp4'), \
             patch('app.upscale_task.upscale_saved_video',return_value=enhanced):
            card.get_by_text('生成 2× 超分',exact=True).click()
            expect(card.get_by_text('2× 超分',exact=True)).to_be_visible(timeout=15000)
        assert manager.get(task['id'])['result']['video'].endswith('/media')
        with page.expect_download() as download:
            card.locator('.job-title').dblclick()
            page.locator('#videoCompareOriginal').click()
            page.locator('#exportVideoCompare').click()
        assert download.value.suggested_filename.endswith('.mp4')
        browser.close()
