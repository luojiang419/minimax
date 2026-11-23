"""新版克隆页的真实浏览器交互；后端受控，不占用真实GPU。"""
import json
import sys
import threading
import subprocess
from io import BytesIO
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright
from app.openjutsu_workflow import DEFAULTS
from PIL import Image


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT/'desktop-workbench/src'), **kwargs)

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path.startswith('/header-test.html'):
            html = '''<!doctype html><html><head><style>body{margin:0}*{box-sizing:border-box}.titlebar{display:flex;align-items:center;justify-content:space-between;height:54px;padding:0 18px}.brand,.title-actions{display:flex;align-items:center;gap:8px}iframe{display:block;width:100%;height:750px;border:0}</style></head><body><div id="minimax-plan"><div class="app"><header class="titlebar"><div class="brand"><span class="brand-mark">H3</span><span>MiniMax Studio</span></div><div class="title-actions"><div class="editor-mode-slot" hidden></div><button class="theme-switch">◐</button></div></header><iframe title="克隆中心"></iframe></div></div><script type="module">
import {mountCloneHeader} from '/clone-toolbar.js';
const frame=document.querySelector('iframe');
window.addEventListener('message',e=>{if(e.source===frame.contentWindow&&e.data.type==='openjutsu-toolbar-state'){const slot=document.querySelector('.editor-mode-slot');mountCloneHeader(slot,frame,e.data);slot.hidden=false;document.querySelector('.app').classList.add('clone-header-active');}});
frame.src='http://localhost:PORT/clone-center/index.html';
</script></body></html>'''.replace('PORT', str(self.server.server_port)).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return
        return super().do_GET()


@pytest.fixture
def ui():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width': 1360, 'height': 900})
        state = {'tasks': [], 'submissions': [], 'assets': 0}
        thumbnail = BytesIO()
        Image.new('RGB', (46, 46), '#79c99e').save(thumbnail, format='JPEG')

        def route(request_route):
            request = request_route.request
            path = request.url.split('/api/')[1]
            if path.endswith('/thumbnail'):
                request_route.fulfill(status=200, content_type='image/jpeg', body=thumbnail.getvalue())
                return
            if path == 'status':
                data = {'running': True}
            elif path == 'clone/openjutsu/config':
                data = {'defaults': DEFAULTS}
            elif path == 'clone/assets' and request.method == 'POST':
                state['assets'] += 1
                data = {'id': str(state['assets']), 'name': 'fixture.mp4', 'duration': 5, 'url': '/media.mp4'}
            elif path == 'clone/openjutsu/tasks' and request.method == 'POST':
                payload = request.post_data_json
                state['submissions'].append(payload)
                data = {'id': 'job'+str(len(state['submissions'])), 'kind': payload['mode'], 'status': 'queued',
                        'request': payload, 'message': '等待生成', 'created_at': 1}
                state['tasks'].insert(0, data)
            elif path == 'clone/openjutsu/tasks':
                data = {'items': state['tasks']}
            elif request.method == 'DELETE':
                data = {'status': 'canceled'}
            else:
                data = {'id': '1', 'name': 'fixture.mp4', 'duration': 5, 'url': '/media.mp4'}
            request_route.fulfill(status=200, content_type='application/json', body=json.dumps(data))

        page.route('**/api/**', route)
        page.goto(f'http://127.0.0.1:{server.server_port}/clone-center/index.html')
        expect(page.locator('#model_model')).to_have_value(DEFAULTS['model'])
        yield page, state
        browser.close()
    server.shutdown()
    server.server_close()


def upload_source(page):
    page.locator('#videoFile').set_input_files({'name': 'source.mp4', 'mimeType': 'video/mp4', 'buffer': b'fixture'})
    expect(page.locator('#sourceName')).to_contain_text('fixture.mp4')


def region_source(page, tmp_path):
    media = tmp_path / 'region.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=384x256:rate=24',
                    '-t', '5', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(media)], check=True)
    page.route('**/media.mp4', lambda route: route.fulfill(path=str(media), content_type='video/mp4'))
    upload_source(page)
    page.wait_for_function('document.querySelector("#sourceVideo").readyState >= 2')
    page.locator('[data-mode=object]').click()
    page.locator('#changeTo').fill('a red coat')


def region_stroke(page, a=(.3, .4), b=(.65, .6)):
    page.wait_for_function('!document.querySelector("#regionVideo").seeking && document.querySelector("#regionVideo").readyState>=2')
    rect = page.locator('#regionCanvas').bounding_box()
    page.mouse.move(rect['x'] + rect['width']*a[0], rect['y'] + rect['height']*a[1])
    page.mouse.down()
    page.mouse.move(rect['x'] + rect['width']*b[0], rect['y'] + rect['height']*b[1], steps=12)
    page.mouse.up()


def saved_region(page, name='paint'):
    return page.evaluate('(name)=>JSON.parse(localStorage.getItem("minimax.openjutsu.draft."+location.origin)).data[name]', name)


def test_brush_eraser_history_keys_and_nonzero_range_survive_submission_and_edit(ui, tmp_path):
    page, state = ui
    region_source(page, tmp_path)
    page.locator('#inTime').fill('1.25')
    page.locator('#outTime').fill('3.75')
    page.locator('#editRegion').click()
    region_stroke(page)
    original = saved_region(page)
    assert len(original) == 1 and original[0]['frame'] == 0 and original[0]['runs']
    page.locator('#regionEraser').click()
    region_stroke(page, (.45, .48), (.5, .51))
    erased = saved_region(page)
    assert sum(erased[0]['runs'][1::2]) < sum(original[0]['runs'][1::2])
    page.locator('#regionUndo').click()
    assert saved_region(page) == original
    page.locator('#regionRedo').click()
    assert saved_region(page) == erased
    page.locator('#regionOverlay').uncheck()
    assert saved_region(page) == erased
    page.locator('#regionOverlay').check()
    page.locator('#regionSeek').fill('24')
    page.locator('#regionBrush').click()
    region_stroke(page)
    expect(page.locator('#regionKeys button')).to_have_count(2)
    assert [p['frame'] for p in saved_region(page)] == [0, 24]
    page.locator('#closeRegion').click()
    page.locator('#generate').click()
    expect(page.locator('#tasks .task')).to_have_count(1)
    request = state['submissions'][0]
    assert request['start'] == 1.25 and request['length'] == 2.5
    assert request['paint'] == saved_region(page)
    page.locator('#tasks button').filter(has_text='重新编辑').click()
    page.reload()
    expect(page.locator('#regionSummary')).to_contain_text('2 个涂画关键帧')
    assert saved_region(page) == request['paint']
    page.locator('#target').fill('hair')
    page.locator('#target').dispatch_event('change')
    assert saved_region(page) == []


def test_add_box_clear_and_mode_specific_payload(ui, tmp_path):
    page, state = ui
    region_source(page, tmp_path)
    page.locator('#editMode').select_option('add')
    page.locator('#generate').click()
    expect(page.locator('#error')).to_contain_text('请先框选')
    assert not state['submissions']
    page.locator('#editRegion').click()
    expect(page.locator('#regionPaintTools')).to_be_hidden()
    region_stroke(page)
    assert saved_region(page, 'placement')[0]['width'] > .3
    page.locator('#regionDelete').click()
    assert not saved_region(page, 'placement')
    page.locator('#regionUndo').click()
    page.locator('#regionClear').click()
    assert not saved_region(page, 'placement')
    page.locator('#regionUndo').click()
    page.locator('#closeRegion').click()
    page.locator('#generate').click()
    expect(page.locator('#tasks .task')).to_have_count(1)
    assert state['submissions'][0]['placement'] and 'paint' not in state['submissions'][0]
    page.locator('#editMode').select_option('remove')
    expect(page.locator('#editRegion')).to_be_hidden()
    expect(page.locator('#pictureSection')).to_be_hidden()


def test_region_editor_fits_phone_and_custom_crop(ui, tmp_path):
    page, _ = ui
    region_source(page, tmp_path)
    page.locator('#parametersToggle').click()
    page.locator('#resolution').select_option('custom')
    page.locator('#width').fill('256')
    page.locator('#height').fill('512')
    page.locator('#height').dispatch_event('change')
    page.locator('#parametersToggle').click()
    page.set_viewport_size({'width': 390, 'height': 844})
    page.locator('#editRegion').click()
    page.wait_for_function('document.querySelector("#regionCanvas").width===256')
    assert page.locator('#regionCanvas').evaluate('(c)=>c.height') == 512
    region_stroke(page)
    painted = saved_region(page)[0]
    assert painted['width'] == 128 and painted['height'] == 256
    assert page.locator('#regionDialog').evaluate('(d)=>d.scrollWidth<=d.clientWidth && d.getBoundingClientRect().right<=innerWidth')


def test_range_preview_does_not_require_photo_and_double_submit_is_blocked(ui):
    page, state = ui
    upload_source(page)
    page.locator('#mask').click()
    expect(page.locator('#tasks')).to_contain_text('替换范围预览')
    assert len(state['submissions']) == 1
    assert state['submissions'][0]['mode'] == 'mask'
    assert state['submissions'][0]['pictures'] == []


def test_character_upload_parameters_and_reload_draft(ui):
    page, state = ui
    upload_source(page)
    page.locator('#pictureFile').set_input_files({'name': 'photo.png', 'mimeType': 'image/png', 'buffer': b'fixture'})
    expect(page.locator('.picture')).to_have_count(1)
    page.locator('#parametersToggle').click()
    page.locator('#resolution').select_option('custom')
    page.locator('#steps').fill('8')
    page.locator('#steps').dispatch_event('change')
    page.locator('#generate').click()
    expect(page.locator('#tasks')).to_contain_text('角色替换')
    request = state['submissions'][0]
    assert request['steps'] == 8 and request['width'] == 384 and request['height'] == 256
    assert len(request['pictures']) == 1
    page.reload()
    expect(page.locator('#steps')).to_have_value('8')
    expect(page.locator('.picture')).to_have_count(1)


def test_modes_accessibility_theme_and_mobile_layout(ui):
    page, _ = ui
    page.locator('[data-mode=object]').click()
    expect(page.locator('#objectSection')).to_be_visible()
    page.locator('[data-mode=face]').click()
    page.locator('#parametersToggle').click()
    expect(page.locator('#faceStyleLabel')).to_be_visible()
    page.locator('[data-mode=color]').click()
    expect(page.locator('#pictureSection')).to_be_hidden()
    expect(page.locator('#generate')).to_have_text('修复色彩')
    for name in ('night', 'ivory', 'pure'):
        page.evaluate('(theme)=>window.postMessage({type:"cloud-h3-state",theme},"*")', name)
        expect(page.locator('html')).to_have_attribute('data-theme', name)
    for width in (390, 768, 1360):
        page.set_viewport_size({'width': width, 'height': 900})
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.set_viewport_size({'width': 1360, 'height': 900})
    page.locator('[data-mode=simple]').click()
    evidence = ROOT/'outputs/openjutsu-validation'
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence/'theme-pure-desktop.png'), full_page=True)


def test_modes_follow_generation_parameters_inside_preview_toolbar(ui):
    page, _ = ui
    page.goto(page.url.replace('/clone-center/index.html', '/header-test.html'))
    frame=page.frame_locator('iframe')
    expect(frame.locator('#modes [data-mode]')).to_have_count(5)
    expect(frame.locator('#modes')).to_be_visible()
    expect(page.locator('.clone-header-toolbar [data-clone-center-mode]')).to_have_count(3)
    assert frame.locator('#modes').evaluate('(node)=>node.previousElementSibling.id')=='parametersToggle'
    header=page.locator('.titlebar').bounding_box()
    panel=frame.locator('#assetsPanel').bounding_box()
    assert abs(panel['y']-header['y']-header['height'])<=1
    frame.locator('#modes [data-mode=object]').click()
    expect(frame.locator('#objectSection')).to_be_visible()
    expect(frame.locator('[data-mode=object]')).to_have_attribute('aria-pressed','true')
    for width in (390,768,1360):
        page.set_viewport_size({'width':width,'height':900})
        assert 54<=page.locator('.titlebar').bounding_box()['height']<=110
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')


@pytest.mark.parametrize('width,height', [(1920, 900), (1360, 768), (1280, 620), (960, 650), (768, 700)])
def test_fixed_workspace_keeps_video_status_and_submit_inside_window(ui, width, height):
    page, _ = ui
    page.set_viewport_size({'width': width, 'height': height})
    page.locator('[data-mode=object]').click()
    page.locator('#parametersToggle').click()
    page.locator('details').evaluate('(element)=>element.open=true')
    page.locator('#tasks').evaluate('''root=>{
      root.replaceChildren();for(let i=0;i<30;i++){
        const card=document.createElement('article');card.className='task';
        card.innerHTML='<strong>克隆任务</strong><p>生成完成，可查看或重新编辑</p>';root.append(card);
      }
    }''')
    geometry = page.evaluate('''()=>{
      const box=selector=>{const r=document.querySelector(selector).getBoundingClientRect();return {top:r.top,bottom:r.bottom,left:r.left,right:r.right,height:r.height};};
      return {height:innerHeight,width:innerWidth,scrollHeight:document.documentElement.scrollHeight,
        scrollWidth:document.documentElement.scrollWidth,preview:box('.preview'),timeline:box('#sourceEditor'),
        generate:box('#generate'),history:box('.history'),videos:[...document.querySelectorAll('.video-shell')].filter(e=>e.offsetHeight>0).map(e=>e.getBoundingClientRect().height),
        parametersScrollable:document.querySelector('.controls-scroll').scrollHeight>document.querySelector('.controls-scroll').clientHeight,
        tasksScrollable:document.querySelector('#tasks').scrollHeight>document.querySelector('#tasks').clientHeight};
    }''')
    assert geometry['scrollHeight'] <= height + 1, geometry
    assert geometry['scrollWidth'] <= width + 1, geometry
    for name in ('preview', 'timeline', 'generate', 'history'):
        assert 0 <= geometry[name]['top'] < geometry[name]['bottom'] <= height, geometry
    assert min(geometry['videos']) > 100, geometry
    assert geometry['tasksScrollable'], geometry
    expect(page.locator('.status')).to_have_count(0)
    page.locator('.controls-scroll').evaluate('''element=>{const overflow=document.createElement('div');
      overflow.style.height='1600px';element.append(overflow);}''')
    before=page.locator('.submit').bounding_box()
    page.locator('.controls-scroll').evaluate('(element)=>element.scrollTop=element.scrollHeight')
    after=page.locator('.submit').bounding_box()
    panel=page.locator('#assetsPanel').bounding_box()
    assert abs(before['y']-after['y'])<1
    assert abs(after['y']+after['height']-panel['y']-panel['height'])<=2
    expect(page.locator('#generate')).to_be_in_viewport(ratio=1)
    assert page.evaluate('window.scrollY') == 0


def test_task_cards_show_thumbnail_parameters_and_live_generation_time_without_recreating_images(ui):
    page, state = ui
    page.clock.install(time=1_800_000_000)
    request = {'source_id': 'source', 'source_name': '原视频.mp4', 'resolution': 'custom', 'width': 384,
               'height': 256, 'length': 2.5, 'steps': 6, 'pictures': [{'id': 'ref'}]}
    state['tasks'] = [
        {'id': 'finished', 'kind': 'simple', 'status': 'done', 'request': request, 'message': '生成完成',
         'created_at': 1799999000, 'started_at': 1799999200, 'completed_at': 1799999485,
         'result': {'video': '/result.mp4', 'width': 384, 'height': 256, 'duration': 2.33}},
        {'id': 'active', 'kind': 'simple', 'status': 'running', 'request': request, 'message': 'H3采样中',
         'created_at': 1799999000, 'started_at': 1799999940, 'progress': 25},
        {'id': 'waiting', 'kind': 'simple', 'status': 'queued', 'request': request, 'message': '等待GPU',
         'created_at': 1799999000}]
    page.locator('#refresh').click()
    finished = page.locator('[data-task-id=finished]')
    active = page.locator('[data-task-id=active]')
    waiting = page.locator('[data-task-id=waiting]')
    expect(finished.locator('.job-elapsed')).to_have_text('耗时 4 分 45 秒')
    expect(finished.locator('.job-meta')).to_contain_text('384×256 · 2.33秒 · 6步 · 1张图')
    expect(finished.locator('.job-thumbnail img')).to_be_visible()
    assert finished.locator('.job-thumbnail img').evaluate('(image)=>image.naturalWidth') == 46
    expect(active.locator('.job-elapsed')).to_have_text('已用 1 分 0 秒')
    expect(waiting.locator('.job-elapsed')).to_be_hidden()
    expect(waiting.locator('.job-thumbnail')).to_have_text('等待中')
    page.clock.run_for(1000)
    expect(active.locator('.job-elapsed')).to_have_text('已用 1 分 1 秒')
    page.evaluate('window.savedTaskImage=document.querySelector("[data-task-id=finished] img")')
    state['tasks'][1]['message'] = '正在解码视频'
    state['tasks'][1]['progress'] = 75
    page.locator('#refresh').click()
    expect(active.locator('.job-message')).to_have_text('正在解码视频')
    assert page.evaluate('window.savedTaskImage===document.querySelector("[data-task-id=finished] img")')
    assert active.locator('.job-progress').evaluate('(element)=>element.value') == 75
    finished.locator('.job-thumbnail').click()
    expect(page.locator('#resultVideo')).to_be_visible()


def test_historical_reedit_restores_io_canvas_and_zero_seed_without_changing_snapshot(ui):
    page,state=ui
    request={'source_id':'1','start':1,'end':3.5,'resolution':'0.2MP 16:9 - 608x352','seed':0,'steps':8,'reference_images':[]}
    state['tasks']=[{'id':'history','engine':'legacy','kind':'generate','status':'done','created_at':1,
                     'request':request,'message':'生成完成','result':{'video':'/result.mp4'}}]
    page.locator('#refresh').click()
    page.locator('[data-task-id=history]').get_by_text('重新编辑',exact=True).click()
    expect(page.locator('#inTime')).to_have_value('1.00')
    expect(page.locator('#outTime')).to_have_value('3.50')
    expect(page.locator('#seed')).to_have_value('0')
    expect(page.locator('#width')).to_have_value('608')
    assert request['seed']==0 and 'mode' not in request
