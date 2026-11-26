"""真实 HTTP 与 Edge 验收原版重构视界，不调用 GPU。"""
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from PIL import Image
from fastapi.responses import HTMLResponse

from tests.test_image_studio_viewer_browser import expect, sync_playwright
from tests.test_atlas_workbench import SOURCE_ID, make_app
from tests.test_image_studio import studio

OUT = Path(__file__).resolve().parents[1] / '.tmp/local-edit-validation'


@pytest.fixture
def atlas_browser(studio, monkeypatch):
    app = make_app(studio, monkeypatch)
    # 复用正式服务的桌面跨域配置，避免同源 iframe 掩盖桌面独有故障。
    from app.server import app as production_app
    cors = next(item for item in production_app.user_middleware if item.cls.__name__ == 'DesktopCors')
    app.add_middleware(cors.cls, **cors.kwargs)

    @app.get('/test-parent')
    def parent():
        return HTMLResponse('<!doctype html><style>body{margin:0}iframe{width:100vw;height:100dvh;border:0}</style>'
                            '<iframe src="/image-studio/?embedded=1"></iframe>')

    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    base = 'http://127.0.0.1:' + str(sock.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(.02)
    assert server.started
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1280,'height':820})
            page.emulate_media(reduced_motion='reduce')
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            yield page, base, errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()


def open_editor(atlas_browser, embedded=False):
    page, base, errors = atlas_browser
    page.goto(base + ('/test-parent' if embedded else '/image-studio/'))
    outer = page.frames[1] if embedded else page.main_frame
    expect(outer.locator('#localEdit')).to_be_enabled()
    with page.expect_event('framenavigated', predicate=lambda frame: '/atlas/index.html' in frame.url) as opened:
        outer.locator('#localEdit').click()
    expect(outer.locator('#localEditFrame')).to_be_visible()
    frame = opened.value
    frame.wait_for_function('window.atlasLocalHost?.getDocument()?.width === 800')
    expect(frame.locator('#artboard > img')).to_be_visible()
    return page, outer, frame, errors


def draw_mark(page, frame, start, end):
    box = frame.locator('#artboard').bounding_box()
    page.mouse.move(box['x'] + start[0]*box['width'], box['y'] + start[1]*box['height'])
    page.mouse.down()
    page.mouse.move(box['x'] + end[0]*box['width'], box['y'] + end[1]*box['height'], steps=10)
    page.mouse.up()


def test_space_drag_pans_without_changing_marks_or_tools(atlas_browser):
    page, _, frame, errors = open_editor(atlas_browser)
    frame.locator('#cutBtn').click()
    draw_mark(page, frame, (.18, .18), (.44, .43))
    page.keyboard.press('Enter')
    frame.locator('.hotspot').first.click()
    frame.locator('#atlasLocalPrompt').fill('保留空格')
    page.keyboard.press('Space')
    expect(frame.locator('#atlasLocalPrompt')).to_have_value('保留空格 ')
    # 富文本编辑器同样保留空格输入，不能被画布快捷键吞掉。
    frame.evaluate('''() => {
      const input = document.createElement('div'); input.id = 'spaceTextInput';
      input.contentEditable = 'true'; input.textContent = 'text';
      document.body.append(input); input.focus();
    }''')
    page.keyboard.press('End')
    page.keyboard.press('Space')
    assert frame.locator('#spaceTextInput').inner_text().replace('\u00a0', ' ') == 'text '
    frame.locator('#spaceTextInput').evaluate('el => el.remove()')
    marks = frame.evaluate('window.atlasLocalHost.getSlots()')
    for tool in ['select', 'rect', 'ellipse', 'lasso', 'zoom']:
        frame.locator(f'#atlasToolRail [data-tool="{tool}"]').click()
        before = frame.evaluate('({x:state.panX,y:state.panY,cut:state.cutMode})')
        page.keyboard.down('Space')
        assert frame.evaluate('state.spaceDown') is True
        assert frame.locator('#artboard').evaluate('el => getComputedStyle(el).cursor') == 'grab'
        box = frame.locator('#artboard').bounding_box()
        x, y = box['x'] + box['width']*.3, box['y'] + box['height']*.3
        page.mouse.move(x, y)
        page.mouse.down()
        assert frame.locator('#artboard').evaluate('el => getComputedStyle(el).cursor') == 'grabbing'
        page.mouse.move(x+42, y+28, steps=6)
        page.mouse.up()
        page.keyboard.up('Space')
        after = frame.evaluate('({x:state.panX,y:state.panY,cut:state.cutMode,space:state.spaceDown,panning:state.panning})')
        assert abs(after['x']-before['x']-42) < 1
        assert abs(after['y']-before['y']-28) < 1
        assert after['cut'] == before['cut'] and not after['space'] and not after['panning']
        assert frame.evaluate('window.atlasLocalHost.getSlots()') == marks
    frame.locator('#atlasToolRail [data-tool=select]').click()
    frame.locator('.hotspot').first.focus()
    before = frame.evaluate('({x:state.panX,y:state.panY})')
    page.keyboard.down('Space')
    assert frame.evaluate('({x:state.panX,y:state.panY})') == before
    box = frame.locator('#artboard').bounding_box()
    page.mouse.move(box['x'] + box['width']*.3, box['y'] + box['height']*.3)
    page.mouse.down()
    assert frame.evaluate('state.panning') is True
    frame.evaluate('window.dispatchEvent(new Event("blur"))')
    assert frame.evaluate('state.spaceDown') is False
    assert frame.evaluate('state.panning') is False
    page.mouse.up()
    page.keyboard.up('Space')
    assert not errors, errors


def test_desktop_origin_upload_reference_and_submit(atlas_browser, studio, monkeypatch):
    from urllib.parse import unquote, urlsplit
    from app.image_studio import WEB_DIR

    def create(request, principal):
        identifier = 'b' * 32
        Image.new('RGB', tuple(map(int, request.size.split('x'))), '#cb4161').save(studio.directory / f'{identifier}.png')
        studio.save('images', {'id': identifier, 'atlas_internal': True})
        return {'id': 'c' * 32, 'status': 'completed', 'images': [{'id': identifier}]}

    monkeypatch.setattr(studio, 'create', create)
    page, base, errors = atlas_browser
    # Edge 的网络页面另需本地网络权限；WebView2 桌面宿主不走该浏览器提示。
    page.context.grant_permissions(['local-network-access'], origin='http://tauri.localhost')
    # 仅宿主静态资源由路由提供；所有 API 和上传均访问真实 HTTP 服务。
    def desktop_asset(route):
        path = WEB_DIR / unquote(urlsplit(route.request.url).path).lstrip('/')
        route.fulfill(path=str(path))

    page.route('http://tauri.localhost/**', desktop_asset)
    page.goto('http://tauri.localhost/image-studio/atlas/index.html?apiBase=' + base + '&source=' + SOURCE_ID)
    page.wait_for_function('window.atlasLocalHost?.getDocument()?.width === 800')
    expect(page.locator('#artboard > img')).to_be_visible()
    original = page.evaluate('window.atlasLocalHost.getDocument().document_id')
    file = studio.directory / (SOURCE_ID + '.png')
    page.locator('#templateInput').set_input_files({'name': 'XSY_8138 - 副本.JPG',
                                                'mimeType': 'image/png', 'buffer': file.read_bytes()})
    page.wait_for_function('(original) => window.atlasLocalHost.getDocument()?.document_id !== original', arg=original)
    page.locator('#cutBtn').click()
    draw_mark(page, page.main_frame, (.18, .18), (.44, .43))
    page.keyboard.press('Enter')
    page.locator('.hotspot').first.click()
    page.locator('#atlasLocalPrompt').fill('只将标定区域改为粉红色')
    page.locator('#atlasLocalPanel > input[type=file]').set_input_files(str(file))
    page.wait_for_function('Object.values(window.atlasLocalEditor.getState().drafts).some(d => d.references.length === 1)')
    page.locator('#atlasLocalParams').click()
    page.locator('#atlasLocalTarget').select_option('region')
    page.locator('#atlasLocalGenerate').click()
    page.wait_for_function('Object.keys(window.atlasLocalEditor?.getState()?.active || {}).length === 1')
    expect(page.locator('#atlasLocalNotice')).to_contain_text('已更新', timeout=15000)
    # 真实桌面来源：允许蒙版、图层蒙版和 WebGL 纹理均来自跨域 API。
    page.locator('#atlasLocalPreviewMask').click()
    expect(page.locator('#atlasLocalMask')).to_be_visible()
    page.locator('#atlasLocalPreviewMask').click()
    page.locator('#atlasToolRail [data-tool=eraser]').click()
    expect(page.locator('#atlasLayerMask')).to_be_visible()
    page.wait_for_function('window.AtlasLayers.maskTools.snapshot().tool === "eraser"')
    page.wait_for_function('window.AtlasLayers.snapshot().preview.ready')
    slot = page.evaluate('window.atlasLocalHost.getSlots()[0]')
    point = [int(slot['x'] + 12), int(slot['y'] + slot['h'] / 2)]

    def pixel():
        return page.evaluate('''async ([x,y]) => {
          const image = new Image(); image.crossOrigin = 'use-credentials';
          image.src = window.atlasLocalEditor.getState().output_url; await image.decode();
          const canvas = document.createElement('canvas'); canvas.width = image.width; canvas.height = image.height;
          const ctx = canvas.getContext('2d'); ctx.drawImage(image,0,0);
          return [...ctx.getImageData(x,y,1,1).data].slice(0,3);
        }''', point)

    assert pixel() == [203, 65, 97]
    box = page.locator('#artboard').bounding_box()
    x, y = box['x'] + point[0] / 800 * box['width'], box['y'] + point[1] / 600 * box['height']
    with page.expect_response(lambda response: '/layers/SLOT_' in response.url and response.request.method == 'POST') as saved:
        page.mouse.click(x, y)
    assert saved.value.ok
    page.wait_for_function('window.AtlasLayers.maskTools.snapshot().pending === 0 && !window.AtlasLayers.maskTools.snapshot().dirty')
    assert pixel() == [88, 125, 105], '橡皮擦应隐藏生成边缘，露出原图'
    page.locator('#atlasMaskClose').click()
    page.evaluate('''async () => {
      const url = new URL(location.href);
      const id = window.atlasLocalHost.getDocument().document_id;
      const response = await fetch('/api/image-studio/atlas/documents/' + id + '/save-work', {method:'POST'});
      if(!response.ok) throw Error('保存作品失败');
      url.searchParams.set('source', (await response.json()).id);
      history.replaceState(null, '', url);
    }''')
    page.reload()
    page.wait_for_function('Object.keys(window.atlasLocalEditor?.getState()?.active || {}).length === 1')
    page.locator('.hotspot').first.click()
    page.locator('#atlasToolRail [data-tool=brush]').click()
    expect(page.locator('#atlasLayerMask')).to_be_visible()
    assert pixel() == [88, 125, 105], '重新载入应保留已擦除边缘'
    box = page.locator('#artboard').bounding_box()
    x, y = box['x'] + point[0] / 800 * box['width'], box['y'] + point[1] / 600 * box['height']
    with page.expect_response(lambda response: '/layers/SLOT_' in response.url and response.request.method == 'POST') as restored:
        page.mouse.click(x, y)
    assert restored.value.ok
    page.wait_for_function('window.AtlasLayers.maskTools.snapshot().pending === 0 && !window.AtlasLayers.maskTools.snapshot().dirty')
    assert pixel() == [203, 65, 97], '画笔应能恢复擦除处'
    page.evaluate('window.atlasClosed = false; window.addEventListener("message", e => {if(e.data?.type === "minimax-atlas-closed") window.atlasClosed = true;})')
    page.locator('#minimaxAtlasBack').click()
    page.wait_for_function('window.atlasClosed')
    assert any(item.get('atlas_document_id') for item in studio.list('images'))
    assert not errors, errors


@pytest.mark.parametrize('embedded', [False, True], ids=['web', 'desktop'])
def test_selected_images_open_as_tabs_and_results_return_to_gallery(atlas_browser, studio, monkeypatch, embedded):
    second = 'd' * 32
    Image.new('RGB', (640, 480), '#3859a1').save(studio.directory / f'{second}.png')
    studio.save('images', {'id': second, 'prompt': '第二张原图', 'width': 640, 'height': 480,
                          'created_at': 2, 'url': f'/api/image-studio/images/{second}/file'})
    count = 0

    def create(request, principal):
        nonlocal count
        count += 1
        identifier = f'{count:032x}'
        Image.new('RGB', tuple(map(int, request.size.split('x'))), '#cb4161').save(studio.directory / f'{identifier}.png')
        studio.save('images', {'id': identifier, 'atlas_internal': True})
        return {'id': identifier, 'status': 'completed', 'images': [{'id': identifier}]}

    monkeypatch.setattr(studio, 'create', create)
    page, base, errors = atlas_browser
    page.goto(base + ('/test-parent' if embedded else '/image-studio/'))
    outer = page.frames[1] if embedded else page.main_frame
    first_card = outer.locator(f'[data-image-id="{SOURCE_ID}"]')
    second_card = outer.locator(f'[data-image-id="{second}"]')
    expect(first_card).to_be_visible()
    first_card.click()
    second_card.click(modifiers=['Control'])
    expect(outer.locator('#selectionCount')).to_have_text('已选 2 张')
    with page.expect_event('framenavigated', predicate=lambda frame: '/atlas/index.html' in frame.url) as opened:
        outer.locator('#localEdit').click()
    frame = opened.value
    frame.wait_for_function('window.atlasLocalHost?.getDocuments().length === 2 && window.atlasLocalHost.getDocument()?.width === 640')
    expect(frame.locator('#designTabs [role=tab]')).to_have_count(2)
    documents = frame.evaluate('window.atlasLocalHost.getDocuments()')
    for index, document in enumerate(documents):
        frame.locator('#designTabs [role=tab]').nth(index).click()
        frame.wait_for_function('(id) => window.atlasLocalHost.getDocument()?.document_id === id', arg=document['id'])
        frame.locator('#cutBtn').click()
        draw_mark(page, frame, (.18, .18), (.44, .43))
        page.keyboard.press('Enter')
        frame.locator('.hotspot').first.click()
        frame.locator('#atlasLocalPrompt').fill(f'第{index+1}张只修改选区颜色')
        if frame.locator('#atlasLocalParams').get_attribute('aria-expanded') == 'false':
            frame.locator('#atlasLocalParams').click()
        frame.locator('#atlasLocalTarget').select_option('region')
        frame.locator('#atlasLocalGenerate').click()
        frame.wait_for_function('Object.keys(window.atlasLocalEditor?.getState()?.active || {}).length === 1')
        expect(frame.locator('#atlasLocalNotice')).to_contain_text('已更新', timeout=15000)
    frame.locator('#minimaxAtlasBack').click()
    expect(outer.locator('#localEditDialog')).not_to_be_visible()
    works = [item for item in studio.list('images') if item.get('atlas_document_id')]
    assert len(works) == 2
    assert {item['atlas_document_id'] for item in works} == {item['id'] for item in documents}
    for work in works:
        expect(outer.locator(f'[data-image-id="{work["id"]}"]')).to_be_visible()
    # 回传结果可直接再次编辑，仍打开原工程和已生成的修改。
    with page.expect_event('framenavigated', predicate=lambda frame: '/atlas/index.html' in frame.url) as reopened:
        outer.locator('#localEdit').click()
    frame = reopened.value
    frame.wait_for_function('window.atlasLocalHost?.getDocument()?.slots.length === 1')
    expect(frame.locator('#designTabs [role=tab]')).to_have_count(1)
    assert frame.evaluate('window.atlasLocalHost.getDocument().document_id') in {item['id'] for item in documents}
    assert count == 2
    assert not errors, errors


@pytest.mark.parametrize('embedded', [False, True], ids=['web','desktop'])
def test_original_confirmation_independent_marks_and_draft_restore(atlas_browser, embedded):
    page, outer, frame, errors = open_editor(atlas_browser, embedded)
    expect(frame.locator('#atlasToolRail')).to_be_visible()
    expect(frame.locator('#atlasLocalPanel')).not_to_be_visible()
    assert frame.evaluate('window.atlasLocalHost.getSlots().length') == 0
    frame.locator('#cutBtn').click()
    draw_mark(page, frame, (.12,.15), (.35,.36))
    expect(frame.locator('#confirmCutBtn')).to_be_enabled()
    assert frame.evaluate('window.atlasLocalHost.getSlots().length') == 0
    page.keyboard.press('Enter')
    frame.wait_for_function('window.atlasLocalHost.getSlots().length === 1')
    frame.locator('.hotspot').first.click()
    expect(frame.locator('#atlasLocalPrompt')).to_be_visible()
    frame.locator('#atlasLocalPrompt').fill('第一处修改要求')
    # 原版选择工具、框选工具与独立标定流程保持一致。
    frame.locator('#fitViewBtn').click()
    frame.locator('#cutBtn').click()
    draw_mark(page, frame, (.61,.13), (.82,.32))
    frame.locator('#confirmCutBtn').click()
    frame.wait_for_function('window.atlasLocalHost.getSlots().length === 2')
    frame.locator('.hotspot').nth(1).click()
    frame.locator('#atlasLocalPrompt').fill('第二处修改要求')
    expect(frame.locator('#atlasLocalPrompt')).to_have_value('第二处修改要求')
    frame.locator('#minimaxAtlasBack').click()
    expect(outer.locator('#localEditDialog')).not_to_be_visible()
    outer.locator('#localEdit').click()
    frame.wait_for_function('document.querySelector("#artboard").getBoundingClientRect().width > 300')
    expect(frame.locator('#atlasLocalPrompt')).to_have_value('第二处修改要求')
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'upstream-editor-{embedded}.png'))
    # 重载页面后工程和修改要求由服务端恢复。
    frame.evaluate('location.reload()')
    frame.wait_for_function('window.atlasLocalHost?.getSlots().length === 2')
    frame.wait_for_function('Object.values(window.atlasLocalEditor?.getState()?.drafts || {}).some(d=>d.prompt === "第二处修改要求")')
    assert not errors, errors


def test_original_ellipse_lasso_and_sidebar_tools(atlas_browser):
    page, _, frame, errors = open_editor(atlas_browser)
    frame.locator('#atlasToolRail [data-tool=ellipse]').click()
    draw_mark(page, frame, (.20,.18), (.45,.48))
    frame.locator('#confirmCutBtn').click()
    frame.wait_for_function('window.atlasLocalHost.getSlots().length === 1')
    frame.locator('.hotspot').first.click()
    expect(frame.locator('#atlasLocalPrompt')).to_be_visible()
    frame.locator('#atlasLocalPrompt').fill('椭圆标定修改')
    frame.locator('#fitViewBtn').click()
    frame.locator('#atlasToolRail [data-tool=lasso]').click()
    box = frame.locator('#artboard').bounding_box()
    points = [(.62,.14),(.82,.16),(.78,.37),(.59,.31),(.62,.14)]
    page.mouse.move(box['x']+points[0][0]*box['width'],box['y']+points[0][1]*box['height'])
    page.mouse.down()
    for x,y in points[1:]:
        page.mouse.move(box['x']+x*box['width'],box['y']+y*box['height'],steps=4)
    page.mouse.up()
    page.keyboard.press('Enter')
    frame.wait_for_function('window.atlasLocalHost.getSlots().length === 2')
    frame.locator('.hotspot').nth(1).click()
    frame.locator('#atlasLocalPrompt').fill('套索标定修改')
    frame.locator('#atlasLayersHandle').click()
    expect(frame.locator('#atlasSharedSidebar')).to_be_visible()
    expect(frame.locator('#atlasLayers article')).to_have_count(2)
    frame.locator('.atlas-queue-handle').click()
    expect(frame.locator('#atlasSidebarTitle')).to_contain_text('版本')
    assert not errors, errors


def test_original_generate_mask_layers_versions_and_result_return(atlas_browser, studio, monkeypatch):
    def create(request, principal):
        identifier = 'b' * 32
        Image.new('RGB', tuple(map(int, request.size.split('x'))), '#cb4161').save(studio.directory / f'{identifier}.png')
        studio.save('images', {'id': identifier, 'atlas_internal': True})
        return {'id':'c'*32, 'status':'completed', 'images':[{'id':identifier}]}

    monkeypatch.setattr(studio, 'create', create)
    page, outer, frame, errors = open_editor(atlas_browser)
    frame.locator('#cutBtn').click()
    draw_mark(page, frame, (.18,.18), (.44,.43))
    page.keyboard.press('Enter')
    frame.locator('.hotspot').first.click()
    frame.locator('#atlasLocalPrompt').fill('只将该区域改成粉红色')
    frame.locator('#atlasLocalParams').click()
    frame.locator('#atlasLocalTarget').select_option('region')
    frame.locator('#atlasLocalGenerate').click()
    frame.wait_for_function('Object.keys(window.atlasLocalEditor?.getState()?.active || {}).length === 1')
    expect(frame.locator('#atlasLocalNotice')).to_contain_text('已更新', timeout=15000)
    expect(outer.locator('#preview')).not_to_have_attribute('src', f'/api/image-studio/images/{SOURCE_ID}/file')
    cards = outer.locator('#gallery [data-image-id]')
    expect(cards).to_have_count(1)
    assert cards.get_attribute('data-image-id') == SOURCE_ID
    thumbnail = cards.locator('img')
    first_thumbnail = thumbnail.get_attribute('src')
    frame.locator('#atlasLayersHandle').click()
    expect(frame.locator('#atlasLayers article')).to_have_count(1)
    frame.locator('#atlasMaskToggle').click()
    expect(frame.locator('#atlasLayerMask')).to_be_visible()
    frame.locator('#atlasToolRail [data-tool=eraser]').click()
    frame.wait_for_function('window.AtlasLayers.maskTools.snapshot().editing')
    box = frame.locator('#artboard').bounding_box()
    page.mouse.click(box['x']+box['width']*.30, box['y']+box['height']*.28)
    frame.wait_for_function('window.AtlasLayers.maskTools.snapshot().pending === 0 && !window.AtlasLayers.maskTools.snapshot().dirty')
    expect(thumbnail).not_to_have_attribute('src', first_thumbnail)
    expect(cards).to_have_count(1)
    frame.locator('#atlasMaskClose').click()
    frame.locator('.atlas-queue-handle').click()
    expect(frame.locator('#atlasSidebarTitle')).to_contain_text('版本')
    OUT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(OUT/'upstream-generated-layers.png'))
    frame.locator('#minimaxAtlasBack').click()
    expect(outer.locator('#localEditDialog')).not_to_be_visible()
    assert any(item.get('atlas_document_id') for item in studio.list('images'))
    assert all(not item.get('atlas_internal') for item in studio.list('images'))
    expect(cards).to_have_count(1)
    outer.locator('#localEdit').click()
    expect(outer.locator('#localEditDialog')).to_be_visible()
    assert frame.evaluate('Object.keys(window.atlasLocalEditor.getState().active).length') == 1
    frame.locator('#minimaxAtlasBack').click()
    assert not errors, errors


def test_original_move_resize_delete_and_undo(atlas_browser):
    page, _, frame, errors = open_editor(atlas_browser)
    frame.locator('#cutBtn').click()
    draw_mark(page, frame, (.15,.16), (.37,.38))
    page.keyboard.press('Enter')
    before = frame.evaluate('window.atlasLocalHost.getSlots()[0]')
    box = frame.locator('.hotspot').first.bounding_box()
    x,y = box['x']+box['width']/2,box['y']+box['height']/2
    page.mouse.move(x,y); page.mouse.down(); page.mouse.move(x+46,y+24,steps=8); page.mouse.up()
    moved = frame.evaluate('window.atlasLocalHost.getSlots()[0]')
    assert moved['x'] > before['x'] + 30 and moved['y'] > before['y'] + 15
    handle = frame.locator('.hotspot .resize-handle.se').bounding_box()
    x,y = handle['x']+handle['width']/2,handle['y']+handle['height']/2
    page.mouse.move(x,y); page.mouse.down(); page.mouse.move(x+35,y+20,steps=8); page.mouse.up()
    resized = frame.evaluate('window.atlasLocalHost.getSlots()[0]')
    assert resized['w'] > moved['w'] + 20 and resized['h'] > moved['h'] + 10
    frame.locator('#undoBtn').click()
    frame.wait_for_function('(w)=>window.atlasLocalHost.getSlots()[0].w === w', arg=moved['w'])
    frame.locator('#redoBtn').click()
    frame.locator('.hotspot').first.focus()
    page.keyboard.press('Delete')
    frame.wait_for_function('window.atlasLocalHost.getSlots().length === 0')
    frame.locator('#undoBtn').click()
    frame.wait_for_function('window.atlasLocalHost.getSlots().length === 1')
    assert not errors, errors


def test_original_editor_narrow_viewport(atlas_browser):
    page, _, _ = atlas_browser
    page.set_viewport_size({'width':390,'height':720})
    _, outer, frame, errors = open_editor(atlas_browser)
    frame.locator('#cutBtn').click()
    draw_mark(page, frame, (.18,.16), (.58,.45))
    expect(frame.locator('#confirmCutBtn')).to_be_enabled()
    frame.locator('#confirmCutBtn').click()
    frame.wait_for_function('window.atlasLocalHost.getSlots().length === 1')
    frame.locator('.hotspot').first.click()
    expect(frame.locator('#atlasLocalPrompt')).to_be_visible()
    editor = frame.locator('#atlasLocalPanel').bounding_box()
    assert 0 <= editor['x'] <= editor['x']+editor['width'] <= 390
    frame.locator('#atlasLocalPrompt').fill('窄屏编辑也保留')
    frame.locator('#minimaxAtlasBack').click()
    expect(outer.locator('#localEditDialog')).not_to_be_visible()
    assert not errors, errors


@pytest.mark.parametrize('embedded', [False, True], ids=['web','desktop'])
def test_original_assistant_settings_reaches_workbench(atlas_browser, embedded):
    page, _, frame, errors = open_editor(atlas_browser, embedded)
    frame.locator('#atlasAssistantDialog').evaluate('el=>el.showModal()')
    if embedded:
        page.evaluate('''() => window.addEventListener('message', event => {
          if(event.data?.type === 'image-studio-settings') window.openedAssistantSettings = true;
        })''')
        frame.locator('[data-assistant-configure]').click()
        page.wait_for_function('window.openedAssistantSettings === true')
    else:
        with page.expect_popup() as opened:
            frame.locator('[data-assistant-configure]').click()
        popup = opened.value
        popup.wait_for_load_state()
        assert '?settings=assistant' in popup.url
        popup.close()
    assert not errors, errors
