"""正式图片页的即时任务卡片、采样进度、平移缩放及全屏动画验收，不调用 GPU。"""

import io
import sys
import threading
import time
from base64 import b64decode
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from tests.test_cloud_h3_browser import BRIDGE  # noqa: E402

OUT = ROOT / 'outputs/image-viewer-validation'


def image(item_id, created=100):
    return {'id':item_id, 'url':f'/test-image/{item_id}.png', 'prompt':f'测试画面 {item_id}',
            'width':800, 'height':600, 'steps':20, 'seed':10, 'native_resolution':True, 'created_at':created}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'web'), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/desktop/index.html':
            bridge = BRIDGE + """<script>
              const fixtureInvoke=window.__TAURI__.core.invoke;
              window.__TAURI__.core.invoke=(command,args)=>command==='service_status'
                ?Promise.resolve({running:true,web_url:location.origin}):fixtureInvoke(command,args);
            </script>"""
            source = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(source.replace('<head>','<head>'+bridge,1).encode())
            return
        if path == '/parent':
            content = b'''<!doctype html><style>body{margin:0}iframe{width:100vw;height:100dvh;border:0}</style>
              <iframe src="/desktop/image-studio/index.html?embedded=1"></iframe>'''
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            self.wfile.write(content)
            return
        if path.startswith('/test-image/'):
            color = {'a':'#57896b','b':'#9c7857','c':'#597ca3'}.get(Path(path).stem, '#a9607c')
            canvas = Image.new('RGB', (800,600), color)
            draw = ImageDraw.Draw(canvas)
            for x in range(0,800,80):
                draw.line((x,0,x,600), fill='#dddddd', width=2)
            draw.ellipse((220,120,580,480), outline='white', width=12)
            output = io.BytesIO()
            canvas.save(output, format='PNG')
            self.send_response(200)
            self.send_header('Content-Type','image/png')
            self.end_headers()
            self.wfile.write(output.getvalue())
            return
        if path.startswith('/desktop/'):
            source = ROOT / 'desktop-workbench/src' / path.removeprefix('/desktop/')
            self.send_response(200)
            self.send_header('Content-Type', self.guess_type(str(source)))
            self.end_headers()
            self.wfile.write(source.read_bytes())
            return
        if path.startswith('/cloud/'):
            self.directory = str(ROOT / 'cloud_service/browser_web')
            self.path = path.removeprefix('/cloud')
        if path.startswith('/assets/'):
            self.path = path.removeprefix('/assets')
        super().do_GET()


@pytest.fixture
def studio():
    server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1280,'height':820})
            errors = []
            page.on('pageerror',lambda error:errors.append(str(error)))
            data = {'jobs':[], 'images':[image('a',103),image('b',102),image('c',101)], 'submitted':[], 'held':[], 'hold':False}

            def api(route):
                path = urlparse(route.request.url).path
                if path == '/api/image-studio/jobs' and route.request.method == 'POST':
                    payload = route.request.post_data_json
                    job = {'id':f'job-{len(data["submitted"])+1}', 'status':'queued', 'phase':'queued',
                           'prompt':payload['prompt'], 'size':payload['size'], 'total':payload['n'], 'completed':0,
                           'images':[], 'message':'等待共用 GPU 队列', 'created_at':time.time()}
                    data['submitted'].append(payload)
                    data['jobs'].insert(0,job)
                    route.fulfill(json=job)
                elif path == '/api/image-studio/jobs':
                    if data['hold']:
                        data['held'].append(route)
                    else:
                        route.fulfill(json={'jobs':data['jobs']})
                elif path == '/api/image-studio/images':
                    route.fulfill(json={'images':data['images']})
                else:
                    route.fulfill(json={'ready':True})

            page.route('**/api/**',api)
            OUT.mkdir(parents=True,exist_ok=True)
            yield page, f'http://127.0.0.1:{server.server_port}', data, errors
            browser.close()
    finally:
        server.shutdown()


def open_page(studio, embedded=False):
    page, base, data, errors = studio
    page.goto(base + ('/parent' if embedded else '/image-studio/'))
    frame = page.frames[1] if embedded else page.main_frame
    frame.wait_for_function('document.querySelector("#preview").naturalWidth === 800')
    return page, frame, data, errors


@pytest.mark.parametrize('embedded', [False, True], ids=['web', 'desktop'])
def test_minimax_image_can_submit_during_model_preparation(studio, embedded):
    page, _, _, _ = studio
    requests = []
    preparation = {'state': 'preparing', 'progress': 28, 'message': '正在下载 MiniMax Image 模型'}

    def prepare(route):
        requests.append(route.request.method)
        route.fulfill(json=preparation)

    page.route('**/api/image-studio/minimax-image/prepare', prepare)
    page, frame, data, errors = open_page(studio, embedded)
    picker = frame.locator('.workflow-picker-trigger')
    picker.click()
    frame.locator('[data-workflow-value="__native__:minimax-image"] .workflow-picker-choice').click()
    panel = frame.locator('#modelPreparation')
    expect(panel).to_contain_text('28%')
    expect(panel).to_contain_text('可以先提交生成')
    frame.locator('#prompt-editor').fill('雪地里的一间木屋')
    expect(frame.locator('#generate')).to_be_enabled()

    with page.expect_response(lambda response: response.url.endswith('/api/image-studio/jobs')
                              and response.request.method == 'POST'):
        frame.locator('#generate').click()
    assert requests.count('POST') == 1
    assert data['submitted'][0]['model'] == 'minimax-image'
    assert data['submitted'][0]['steps'] == 6

    preparation.update(state='failed', message='测试下载失败')
    expect(panel).to_contain_text('测试下载失败')
    expect(frame.locator('#generate')).to_be_enabled()
    picker.click()
    frame.locator('[data-workflow-value="__native__:qwen-image-2.1"] .workflow-picker-choice').click()
    expect(panel).to_be_hidden()
    assert not errors, errors


@pytest.mark.parametrize('entry', ['web', 'desktop', 'cloud'])
def test_generated_images_can_be_reused_as_references(studio, entry):
    if entry == 'cloud':
        page, base, data, errors = studio
        page.goto(base + '/cloud/image-studio/index.html')
        frame = page.main_frame
        frame.wait_for_function('document.querySelector("#preview").naturalWidth === 800')
    else:
        page, frame, data, errors = open_page(studio, embedded=entry == 'desktop')
    reuse = frame.locator('#reuseImages')
    gallery = frame.locator('#gallery')
    references = frame.locator('#referenceList .ref')
    prompt = frame.locator('#prompt')
    prompt.evaluate("(el) => { el.value = '保留这段描述'; el.dispatchEvent(new Event('input')); }")
    assert reuse.evaluate('el => el.nextElementSibling.id') == 'useVideo'
    expect(reuse).to_have_text('设为参考图')

    gallery.locator('[data-image-id="c"]').click()
    reuse.click()
    expect(references).to_have_count(1)
    gallery.locator('[data-image-id="a"]').click()
    gallery.locator('[data-image-id="b"]').click(modifiers=['Control'])
    blocked = '**/test-image/b.png'
    page.route(blocked, lambda route: route.fulfill(status=503))
    reuse.click()
    expect(frame.locator('#notice')).to_contain_text('设为参考图失败')
    expect(references).to_have_count(1)
    page.unroute(blocked)

    frame.locator('#imageModel').evaluate("(el) => { el.value = 'zimage'; }")
    reuse.click()
    expect(frame.locator('#notice')).to_contain_text('当前还能添加 0 张参考图')
    expect(references).to_have_count(1)
    frame.locator('#imageModel').evaluate("(el) => { el.value = 'qwen-image-2.1'; }")
    reuse.click()
    expect(references).to_have_count(3)
    expect(prompt).to_have_value('保留这段描述')
    expect(frame.locator('#referenceCount')).to_have_text('3 / 20')
    with page.expect_response(lambda response: response.url.endswith('/api/image-studio/jobs')
                              and response.request.method == 'POST'):
        frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(1)
    submitted = data['submitted'][0]['image']
    colors = [Image.open(io.BytesIO(b64decode(url.split(',', 1)[1]))).getpixel((10, 10))[:3] for url in submitted]
    assert colors == [(89, 124, 163), (87, 137, 107), (156, 120, 87)]
    assert not errors, errors


def test_immediate_task_cards_and_nonblocking_real_progress(studio):
    page, frame, data, errors = open_page(studio)
    data['hold'] = True
    frame.locator('#prompt-editor').fill('第一项图片创作')
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_contain_text('生成中')
    expect(frame.locator('#progress')).to_be_visible()
    expect(frame.locator('#generate')).to_be_enabled()
    frame.locator('#closeProgress').click()
    frame.locator('#prompt-editor').fill('第二项图片创作')
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(2)
    expect(frame.locator('#generate')).to_be_enabled()
    frame.locator('#gallery [data-job-id="job-1"]').click()
    job = data['jobs'][1]
    job.update(status='running', phase='sampling', sample_step=3, sample_total=20, message='图片采样 3/20')
    data['hold'] = False
    for route in data['held']:
        route.fulfill(json={'jobs':data['jobs']})
    frame.locator('#refresh').click()
    expect(frame.locator('#progressValue')).to_contain_text('15%')
    assert frame.locator('#sampleProgress').get_attribute('value') == '15'
    assert 'is-active' in frame.locator('[data-image-step="2"]').get_attribute('class')
    page.screenshot(path=str(OUT / 'sampling-progress.png'))
    finished = image('finished',time.time())
    job.update(status='completed',phase='completed',completed=1,images=[finished])
    data['images'].insert(0,finished)
    frame.locator('#refresh').click()
    expect(frame.locator('#gallery [data-image-id="finished"]')).to_be_visible()
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_have_count(0)
    expect(frame.locator('#gallery [data-job-id="job-2"]')).to_have_count(1)
    expect(frame.locator('#progress')).to_be_hidden()
    expect(frame.locator('#preview')).to_have_attribute('src',finished['url'] if finished['url'].startswith('http') else f'{page.url.split("/image-studio")[0]}{finished["url"]}')
    assert [item['prompt'] for item in data['submitted']] == ['第一项图片创作','第二项图片创作']
    assert not errors, errors


@pytest.mark.parametrize('embedded',[False,True])
def test_zoom_pan_keyboard_switch_and_animated_escape(studio, embedded):
    page, frame, data, errors = open_page(studio,embedded)
    frame.locator('#prompt-editor').fill('方向键仍可编辑这段文字')
    frame.locator('#prompt-editor').press('ArrowRight')
    assert frame.locator('#preview').get_attribute('src').endswith('/a.png')
    frame.locator('#gallery [data-image-id="b"]').click()
    expect(frame.locator('#preview')).to_have_attribute('src',f'{studio[1]}/test-image/b.png')
    assert frame.locator('#preview').evaluate("el=>el.getAnimations().some(a=>a.effect.getTiming().easing.includes('cubic-bezier'))")
    frame.locator('#gallery [data-image-id="a"]').click()
    expect(frame.locator('#preview')).to_have_attribute('src',f'{studio[1]}/test-image/a.png')
    stage = frame.locator('#previewStage')
    stage.hover()
    page.mouse.wheel(0,-400)
    expect(frame.locator('#previewScale')).not_to_have_text('100%')
    frame.wait_for_timeout(200)
    before = frame.locator('#preview').evaluate('el=>getComputedStyle(el).transform')
    box = stage.bounding_box()
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
    page.mouse.down()
    page.mouse.move(box['x']+box['width']/2+65,box['y']+box['height']/2+40,steps=4)
    page.mouse.up()
    assert frame.locator('#preview').evaluate('el=>getComputedStyle(el).transform') != before
    assert not frame.locator('#imageDialog').evaluate('el=>el.open')
    frame.locator('#previewReset').click()
    expect(frame.locator('#previewScale')).to_have_text('100%')
    frame.locator('#preview').click(force=True)
    expect(frame.locator('#imageDialog')).to_be_visible()
    frame.wait_for_timeout(300)
    full = frame.locator('#imageDialog').bounding_box()
    assert full['width'] >= 1278 and full['height'] >= 818
    frame.locator('#viewerStage').hover()
    page.mouse.wheel(0,-350)
    expect(frame.locator('#viewerScale')).not_to_have_text('100%')
    frame.wait_for_timeout(180)
    before=frame.locator('#largeImage').evaluate('el=>getComputedStyle(el).transform')
    box=frame.locator('#viewerStage').bounding_box()
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
    page.mouse.down()
    page.mouse.move(box['x']+box['width']/2+45,box['y']+box['height']/2+30,steps=3)
    page.mouse.up()
    assert frame.locator('#largeImage').evaluate('el=>getComputedStyle(el).transform')!=before
    frame.locator('#closeDialog').press('ArrowRight')
    expect(frame.locator('#largeImage')).to_have_attribute('src', f'{page.url.split("/parent")[0].split("/image-studio")[0]}/test-image/b.png')
    expect(frame.locator('#viewerPosition')).to_have_text('2 / 3')
    assert frame.locator('#largeImage').evaluate("el=>el.getAnimations().some(a=>a.effect.getTiming().easing.includes('cubic-bezier'))")
    expect(frame.locator('#viewerScale')).to_have_text('100%')
    frame.locator('#closeDialog').press('ArrowRight')
    expect(frame.locator('#viewerPosition')).to_have_text('3 / 3')
    frame.locator('#closeDialog').press('ArrowLeft')
    expect(frame.locator('#viewerPosition')).to_have_text('2 / 3')
    frame.wait_for_function('document.querySelector("#largeImage").getAnimations().every(animation=>animation.playState==="finished")')
    page.screenshot(path=str(OUT / f'fullscreen-{embedded}.png'))
    frame.locator('#closeDialog').press('Escape')
    assert frame.locator('#imageDialog').evaluate('el=>el.open && el.classList.contains("is-closing")')
    assert frame.locator('#imageDialog').evaluate("el=>el.getAnimations().some(a=>a.effect.getTiming().easing.includes('cubic-bezier'))")
    frame.wait_for_function('!document.querySelector("#imageDialog").open')
    assert frame.locator('#preview').get_attribute('src').endswith('/b.png')
    assert not errors, errors


def test_background_completion_does_not_interrupt_fullscreen_and_failure_is_visible(studio):
    page, frame, data, errors = open_page(studio)
    frame.locator('#prompt-editor').fill('后台创作')
    frame.locator('#generate').click()
    frame.locator('#zoom').click()
    expect(frame.locator('#imageDialog')).to_be_visible()
    selected = frame.locator('#largeImage').get_attribute('src')
    job = data['jobs'][0]
    finished = image('background',time.time())
    job.update(status='completed',phase='completed',completed=1,images=[finished])
    data['images'].insert(0,finished)
    frame.evaluate('document.querySelector("#refresh").click()')
    expect(frame.locator('#gallery [data-image-id="background"]')).to_have_count(1)
    assert frame.locator('#largeImage').get_attribute('src') == selected
    frame.locator('#closeDialog').press('Escape')
    frame.wait_for_function('!document.querySelector("#imageDialog").open')
    assert frame.locator('#progress').is_hidden()
    job.update(status='failed',phase='failed',error='测试：显存不足')
    frame.locator('#refresh').click()
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_contain_text('生成失败')
    frame.locator('#gallery [data-job-id="job-1"]').click()
    expect(frame.locator('#progressText')).to_have_text('测试：显存不足')
    assert not errors, errors


def test_mobile_fullscreen_and_reduced_motion(studio):
    page, base, data, errors = studio
    page.set_viewport_size({'width':390,'height':844})
    page.emulate_media(reduced_motion='reduce')
    page, frame, data, errors = open_page(studio)
    frame.locator('#zoom').click()
    expect(frame.locator('#imageDialog')).to_be_visible()
    assert frame.locator('#imageDialog').evaluate('el=>el.scrollWidth<=el.clientWidth')
    for control in ['previousImage','nextImage','viewerReset','closeDialog']:
        box = frame.locator('#'+control).bounding_box()
        assert box['x'] >= 0 and box['x'] + box['width'] <= 391
    page.screenshot(path=str(OUT / 'mobile-fullscreen.png'))
    frame.locator('#closeDialog').press('Escape')
    frame.wait_for_function('!document.querySelector("#imageDialog").open')
    assert not errors, errors


def test_workbench_fullscreen_covers_dock_and_restores_page(studio):
    page, base, data, errors = studio
    page.goto(base + '/desktop/index.html')
    page.locator('.dock [data-target="image"]').click()
    frame = page.frame_locator('.image-studio-frame')
    frame.locator('#preview').wait_for(state='visible')
    page.wait_for_function('document.querySelector(".image-studio-frame").contentDocument.querySelector("#preview").naturalWidth===800')
    before = page.locator('.image-studio-frame').bounding_box()
    frame.locator('#zoom').click()
    page.wait_for_function('document.querySelector("#minimax-plan").classList.contains("image-viewer-open")')
    full = page.locator('.image-studio-frame').bounding_box()
    assert full['x'] == 0 and full['y'] == 0
    assert full['width'] == 1280 and full['height'] == 820, page.evaluate("""() => {
      const parent=document.querySelector('[data-page="image"]'), frame=parent.querySelector('iframe');
      return [parent,frame].map(element=>({height:getComputedStyle(element).height,padding:getComputedStyle(element).padding,position:getComputedStyle(element).position,rect:element.getBoundingClientRect().toJSON()}));
    }""")
    frame.locator('#imageDialog').evaluate('el=>Promise.all(el.getAnimations().map(animation=>animation.finished.catch(()=>{})))')
    page.screenshot(path=str(OUT / 'workbench-fullscreen.png'))
    frame.locator('#closeDialog').press('Escape')
    page.wait_for_function('!document.querySelector("#minimax-plan").classList.contains("image-viewer-open")')
    after = page.locator('.image-studio-frame').bounding_box()
    assert abs(after['height'] - before['height']) < 1
    assert not errors, errors


def test_unavailable_image_clears_old_preview_and_next_selection_recovers(studio):
    page, base, data, errors = studio
    # 在缩略图加载前制造缺失，避免预解码复用浏览器已有的成功图片缓存。
    page.route('**/test-image/b.png',lambda route:route.fulfill(status=404))
    page, frame, data, errors = open_page(studio)
    frame.locator('#gallery [data-image-id="b"]').click()
    expect(frame.locator('#notice')).to_contain_text('图片加载失败')
    assert frame.locator('#preview').get_attribute('src') is None
    frame.locator('#gallery [data-image-id="c"]').click()
    expect(frame.locator('#preview')).to_have_attribute('src',f'{studio[1]}/test-image/c.png')
    frame.wait_for_function('document.querySelector("#preview").naturalWidth===800')
    assert not errors, errors
