"""实际触摸浏览器覆盖手机竖横屏、素材输入、日志弹窗与网络中断。"""
from pathlib import Path
from urllib.parse import urlparse

import pytest

from tests.test_image_studio_viewer_browser import expect, image
from tests.test_shared_browser_workbench import install

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/web-mobile-191'


@pytest.fixture
def mobile(studio, request):
    original, base, _, _ = studio
    width, height = getattr(request, 'param', (390,844))
    context = original.context.browser.new_context(viewport={'width':width,'height':height},is_mobile=True,has_touch=True)
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    def fallback(route):
        path = urlparse(route.request.url).path
        if path == '/api/image-studio/images': return route.fulfill(json={'images':[image('a',103),image('b',102),image('c',101)]})
        if path == '/api/image-studio/jobs': return route.fulfill(json={'jobs':[]})
        if path == '/api/workbench/log': return route.fulfill(body='desktop-service-events.jsonl\n{"exit_code":7,"stop_source":"tray.stop"}\n',content_type='text/plain')
        return route.fulfill(json={'ready':True})
    page.route('**/api/**', fallback)
    result = install((page,base,{},errors))
    OUT.mkdir(exist_ok=True,parents=True)
    yield result
    context.close()


@pytest.mark.parametrize('mobile', [(320,568),(390,844),(430,932),(844,390)], indirect=True)
def test_touch_navigation_pages_and_controls_fit(mobile):
    page, _, _, errors, dialogs = mobile
    width, height = page.viewport_size.values()
    for name in ['overview','workbench','image','clone','works','settings']:
        page.locator(f'.dock [data-target="{name}"]').tap()
        expect(page.locator(f'.page[data-page="{name}"]')).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name
        scope = page
        if name == 'workbench':
            toggle = page.locator('.task-rail-toggle')
            toggle.tap()
            expect(toggle).to_have_attribute('aria-expanded','false')
            toggle.tap()
            expect(toggle).to_have_attribute('aria-expanded','true')
        if name == 'image':
            scope = page.frame_locator('.image-studio-frame')
            expect(scope.locator('#preview')).to_be_visible()
            assert scope.locator('body').evaluate('body=>getComputedStyle(body).backgroundColor !== "rgba(0, 0, 0, 0)"')
            scope.locator('#prompt-editor').fill('手机端保留创作需求')
            scope.locator('#clearInput').tap()
            expect(scope.locator('#prompt')).to_have_value('')
        if name == 'clone':
            scope = page.frame_locator('.clone-center-frame')
            for target in ['workspace','queue','flow']:
                scope.locator(f'[data-clone-mobile-target="{target}"]').tap()
                expect(scope.locator('body')).to_have_attribute('data-clone-mobile-view',target)
            scope.locator('#supplement-editor').fill('手机克隆需求')
            expect(scope.locator('#generate')).to_be_visible()
        if name == 'works':
            for card in page.locator('.work-card').all():
                box = card.bounding_box()
                assert box['x'] >= 0 and box['x'] + box['width'] <= width + 1
        if name == 'settings':
            page.get_by_role('button',name='关于与诊断',exact=True).tap()
            expect(page.locator('.about-open-log')).to_be_visible()
            page.locator('.about-open-log').tap()
            log = page.get_by_role('dialog',name='服务诊断日志')
            expect(log.locator('pre')).to_contain_text('exit_code')
            log.get_by_role('button',name='关闭',exact=True).tap()
        assert scope.locator('body').evaluate('()=>document.documentElement.scrollWidth <= innerWidth'), name
        dock = page.locator('.dock').bounding_box()
        assert dock['y'] >= 0 and dock['y']+dock['height'] <= height + 1
        page.screenshot(path=str(OUT/f'mobile-{width}-{height}-{name}.png'))
    assert not errors, errors
    assert not dialogs, dialogs


def test_log_dialog_is_in_page_refreshable_and_handles_offline(mobile):
    page, _, _, errors, dialogs = mobile
    page.get_by_role('button',name='打开日志',exact=True).first.tap()
    log = page.get_by_role('dialog',name='服务诊断日志')
    expect(log).to_be_visible()
    expect(log.locator('pre')).to_contain_text('"exit_code":7')
    assert page.context.pages == [page]
    page.route('**/api/workbench/log', lambda route: route.abort('connectionrefused'))
    log.get_by_role('button',name='刷新',exact=True).tap()
    expect(log.locator('[role=status]')).not_to_contain_text('正在读取')
    expect(log.get_by_role('button',name='刷新',exact=True)).to_be_enabled()
    log.get_by_role('button',name='关闭',exact=True).tap()
    expect(log).not_to_be_visible()
    page.route('**/api/node-info',lambda route:route.abort('connectionrefused'))
    page.wait_for_timeout(1300)
    status = page.evaluate("window.__TAURI__.core.invoke('service_status')")
    assert status['running'] is False and '未连接' in status['message']
    reconnect = page.evaluate("window.__TAURI__.core.invoke('start_service').catch(error=>({error:error.message}))")
    assert '主机' in reconnect['error'] and '网络' in reconnect['error']
    assert not errors, errors
    assert not dialogs, dialogs


def test_keyboard_height_keeps_draft_and_restores_navigation(mobile):
    page, _, _, errors, _ = mobile
    page.locator('.dock [data-target="workbench"]').tap()
    page.locator('.reference-editor').fill('软键盘打开后保留草稿')
    page.evaluate("Object.defineProperty(visualViewport,'height',{configurable:true,value:420});visualViewport.dispatchEvent(new Event('resize'))")
    expect(page.locator('html')).to_have_class('keyboard-open')
    expect(page.locator('.dock')).to_be_hidden()
    assert page.locator('.app').bounding_box()['height'] == 420
    expect(page.locator('.work-prompt')).to_have_value('软键盘打开后保留草稿')
    page.evaluate("delete visualViewport.height;visualViewport.dispatchEvent(new Event('resize'))")
    expect(page.locator('.dock')).to_be_visible()
    assert not errors, errors


def touch(cdp, kind, points):
    cdp.send('Input.dispatchTouchEvent', {'type':kind,'touchPoints':[{'x':x,'y':y,'id':index} for index,(x,y) in enumerate(points)]})


def test_phone_image_connection_uses_key_once_without_local_storage(mobile):
    page, _, _, errors, _ = mobile
    connected = False
    seen = []
    def auth(route):
        nonlocal connected
        path = urlparse(route.request.url).path
        if path == '/api/image-studio/session':
            if route.request.method == 'DELETE': connected = False; return route.fulfill(json={'authenticated':False})
            seen.append(route.request.headers.get('authorization'))
            connected = True
            return route.fulfill(json={'authenticated':True})
        if not connected: return route.fulfill(status=401,json={'detail':'请提供 API Key'})
        if path.endswith('/images'): return route.fulfill(json={'images':[]})
        if path.endswith('/jobs'): return route.fulfill(json={'jobs':[]})
        return route.fulfill(json={'ready':True,'browser_authenticated':True})
    page.route('**/api/image-studio/**',auth)
    page.locator('.dock [data-target="image"]').tap()
    frame = page.frame_locator('.image-studio-frame')
    expect(frame.locator('#imageConnection')).to_be_visible()
    frame.locator('#prompt-editor').fill('连接前保留的手机草稿')
    frame.locator('#imageConnection').tap()
    dialog = frame.get_by_role('dialog',name='连接图片服务')
    dialog.locator('input').fill('fixture-only-phone-key')
    dialog.get_by_role('button',name='连接',exact=True).tap()
    expect(dialog).not_to_be_visible()
    expect(frame.locator('#imageConnection')).to_have_text('图片连接设置')
    expect(frame.locator('#prompt')).to_have_value('连接前保留的手机草稿')
    assert seen == ['Bearer fixture-only-phone-key']
    assert 'fixture-only-phone-key' not in frame.locator('body').evaluate('()=>JSON.stringify(localStorage)+JSON.stringify(sessionStorage)')
    assert not errors, errors


def test_mobile_image_viewer_pinch_and_swipe(mobile):
    page, _, _, errors, _ = mobile
    page.locator('.dock [data-target="image"]').tap()
    frame = page.frame_locator('.image-studio-frame')
    expect(frame.locator('#preview')).to_be_visible()
    frame.locator('#zoom').tap()
    expect(frame.locator('#imageDialog')).to_be_visible()
    stage = frame.locator('#viewerStage').bounding_box()
    x, y = stage['x']+stage['width']/2,stage['y']+stage['height']/2
    cdp = page.context.new_cdp_session(page)
    touch(cdp,'touchStart',[(x-30,y),(x+30,y)])
    touch(cdp,'touchMove',[(x-65,y),(x+65,y)])
    touch(cdp,'touchEnd',[])
    page.wait_for_function("document.querySelector('.image-studio-frame').contentDocument.querySelector('#viewerScale').textContent !== '100%'")
    frame.locator('#viewerReset').tap()
    expect(frame.locator('#viewerScale')).to_have_text('100%')
    before = frame.locator('#largeImage').get_attribute('src')
    touch(cdp,'touchStart',[(x+80,y)])
    touch(cdp,'touchMove',[(x-80,y)])
    touch(cdp,'touchEnd',[])
    expect(frame.locator('#largeImage')).not_to_have_attribute('src',before)
    frame.locator('#closeDialog').tap()
    expect(frame.locator('#imageDialog')).not_to_be_visible()
    assert not errors, errors
