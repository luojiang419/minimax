"""新版克隆页的真实浏览器交互；后端受控，不占用真实GPU。"""
import json
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright
from app.openjutsu_workflow import DEFAULTS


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

        def route(request_route):
            request = request_route.request
            path = request.url.split('/api/')[1]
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


def test_header_hosts_all_modes_and_legacy_in_one_row_across_iframe_origins(ui):
    page, _ = ui
    page.goto(page.url.replace('/clone-center/index.html', '/header-test.html'))
    toolbar = page.locator('.clone-header-toolbar')
    expect(toolbar.locator('[data-clone-mode]')).to_have_count(5)

    expect(toolbar.get_by_text('云端克隆 / 旧任务')).to_be_visible()
    frame = page.frame_locator('iframe')
    expect(frame.locator('#modes')).to_be_hidden()
    expect(frame.locator('.pagehead')).to_have_count(0)
    toolbar.locator('[data-clone-mode=object]').click()
    expect(frame.locator('#objectSection')).to_be_visible()
    expect(toolbar.locator('[data-clone-mode=object]')).to_have_attribute('aria-pressed', 'true')
    for width in (390, 768, 1360):
        page.set_viewport_size({'width': width, 'height': 900})
        assert page.locator('.titlebar').bounding_box()['height'] == 54
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    toolbar.get_by_text('云端克隆 / 旧任务', exact=True).click()
    expect(frame.locator('#openNewClone')).to_be_attached()
    expect(frame.locator('.pagehead')).to_have_count(0)
    expect(toolbar.get_by_text('新版克隆', exact=True)).to_be_visible()
    toolbar.get_by_text('新版克隆', exact=True).click()
    expect(frame.locator('#generate')).to_be_visible()
    expect(toolbar.locator('[data-clone-mode]')).to_have_count(5)


@pytest.mark.parametrize('width,height', [(1920, 900), (1360, 768), (1280, 620), (960, 650), (768, 700)])
def test_fixed_workspace_keeps_video_status_and_submit_inside_window(ui, width, height):
    page, _ = ui
    page.set_viewport_size({'width': width, 'height': height})
    page.locator('[data-mode=object]').click()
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
        scrollWidth:document.documentElement.scrollWidth,preview:box('.preview'),status:box('#status'),
        generate:box('#generate'),history:box('.history'),videos:[...document.querySelectorAll('.video-shell')].map(e=>e.getBoundingClientRect().height),
        parametersScrollable:document.querySelector('.controls-scroll').scrollHeight>document.querySelector('.controls-scroll').clientHeight,
        tasksScrollable:document.querySelector('#tasks').scrollHeight>document.querySelector('#tasks').clientHeight};
    }''')
    assert geometry['scrollHeight'] <= height + 1, geometry
    assert geometry['scrollWidth'] <= width + 1, geometry
    for name in ('preview', 'status', 'generate', 'history'):
        assert 0 <= geometry[name]['top'] < geometry[name]['bottom'] <= height, geometry
    assert min(geometry['videos']) > 100, geometry
    assert geometry['parametersScrollable'] and geometry['tasksScrollable'], geometry
    page.locator('.controls-scroll').evaluate('(element)=>element.scrollTop=element.scrollHeight')
    expect(page.locator('#generate')).to_be_in_viewport(ratio=1)
    assert page.evaluate('window.scrollY') == 0
