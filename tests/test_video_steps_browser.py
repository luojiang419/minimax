"""真实页面回归：步数编辑状态不能依赖工作流刷新与设置响应的先后顺序。"""
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.test_image_studio_viewer_browser import expect
from tests.test_shared_browser_workbench import SPEC, install

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=['web', 'desktop'])
def video_page(studio, request):
    page, base, data, errors, dialogs = install(studio)
    page.set_default_timeout(8000)
    if request.param == 'desktop':
        def desktop_asset(route):
            name = urlsplit(route.request.url).path.split('/assets/studio/', 1)[1]
            source = ROOT/'desktop-workbench/src'/name
            if source.is_file():
                route.fulfill(body=source.read_bytes(), content_type=(
                    'text/javascript' if source.suffix in ('.js', '.mjs') else
                    'text/css' if source.suffix == '.css' else 'application/octet-stream'))
            else:
                route.fallback()
        page.route('**/assets/studio/**', desktop_asset)
    state = {'mode': 'standard', 'refresh': 0}

    def workflows(route):
        state['refresh'] += 1
        route.fulfill(json={'defaults': {'视频': 'custom-video'}, 'workflows': [
            {'id': 'custom-video', 'name': f'测试视频 {state["refresh"]}', 'type': '视频',
             'ready': True, 'supported': True, 'steps': 20}]})

    page.route('**/api/workflows', workflows)
    page.route('**/api/config', lambda route: route.fulfill(json={
        'resolutions': [SPEC], 'defaults': {'resolution': SPEC, 'duration': 2, 'steps': 12},
        'acceleration_mode': state['mode']}))
    page.reload()
    try:
        page.wait_for_function('document.querySelector(".video-workflow-select").options.length === 3', timeout=8000)
    except Exception:
        assert not errors, errors
        assert not page.locator('.browser-boot-error').count(), page.locator('body').inner_text()
        raise
    page.locator('.dock [data-target="workbench"]').click()
    yield page, data, state, errors, dialogs


def refresh_workflows(page, state):
    expected = state['refresh'] + 1
    page.evaluate('window.dispatchEvent(new Event("workflow-center-changed"))')
    expect(page.locator('.video-workflow-select option').first).to_contain_text(f'测试视频 {expected}')


def test_workflow_refresh_preserves_editability_input_and_submission(video_page):
    page, data, state, errors, dialogs = video_page
    steps = page.locator('.steps-input')
    expect(steps).to_be_enabled()
    steps.fill('28')
    for _ in range(3):
        refresh_workflows(page, state)
        expect(steps).to_be_enabled()
        expect(steps).to_have_value('28')
    # 设置页重新读取配置，不应覆盖工作流上的本次输入。
    page.locator('.dock [data-target="settings"]').click()
    page.locator('.dock [data-target="workbench"]').click()
    expect(steps).to_be_enabled()
    expect(steps).to_have_value('28')
    steps.fill('32')
    page.locator('.prompt-editor-wrap .reference-editor').fill('小猫沿海边散步')
    with page.expect_response(lambda r: r.url.endswith('/api/generate-upload') and r.request.method == 'POST'):
        page.locator('.generate').click()
    assert '32' in data['submitted'][-1]
    assert 'custom-video' in data['submitted'][-1]
    expect(steps).to_be_enabled()
    assert not errors, errors
    assert not dialogs, dialogs


@pytest.mark.parametrize(('mode', 'fixed'), [('turbo_8step', '8'), ('vsa_4step', '4')])
def test_switch_legacy_fixed_mode_and_workflow_without_reload(video_page, mode, fixed):
    page, data, state, errors, dialogs = video_page
    state['mode'] = mode
    # 进入设置页会重新加载性能配置；无需重载页面。
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="generation"]').click()
    with page.expect_response(lambda r: r.url.endswith('/api/config')):
        page.locator('.performance-acceleration').select_option(mode)
    expect(page.locator('.performance-acceleration')).to_be_enabled()
    page.locator('.dock [data-target="workbench"]').click()
    steps = page.locator('.steps-input')
    expect(steps).to_be_enabled()
    steps.fill('31')
    refresh_workflows(page, state)
    expect(steps).to_have_value('31')
    selector = page.locator('.video-workflow-select')
    for _ in range(2):
        selector.select_option('__legacy__',force=True)
        expect(steps).to_be_disabled()
        expect(steps).to_have_value(fixed)
        selector.select_option('custom-video',force=True)
        expect(steps).to_be_enabled()
        expect(steps).to_have_value('20')
        steps.fill('29')
    # 切回普通采样后，原有配置也必须立即恢复输入。
    state['mode'] = 'standard'
    page.locator('.dock [data-target="settings"]').click()
    with page.expect_response(lambda r: r.url.endswith('/api/config')):
        page.locator('.performance-acceleration').select_option('standard')
    page.locator('.dock [data-target="workbench"]').click()
    selector.select_option('__legacy__',force=True)
    expect(steps).to_be_enabled()
    steps.fill('33')
    refresh_workflows(page, state)
    expect(steps).to_have_value('33')
    assert not errors, errors
    assert not dialogs, dialogs


@pytest.mark.parametrize('source', ['web', 'desktop'])
def test_cloud_refresh_keeps_limit_and_local_switch_unlocks_without_reload(studio, source):
    page, base, _, errors, dialogs = install(studio)
    if source == 'web':
        def web_asset(route):
            name = urlsplit(route.request.url).path.split('/desktop/', 1)[1]
            path = ROOT/'web/studio'/name
            if path.is_file() and path.suffix in ('.js', '.mjs'):
                route.fulfill(body=path.read_bytes(), content_type='text/javascript')
            else:
                route.fallback()
        page.route('**/desktop/**', web_asset)
    page.route('**/api/workflows', lambda route: route.fulfill(json={
        'defaults': {'视频': 'custom-video'}, 'workflows': [
            {'id': 'custom-video', 'name': '测试视频', 'type': '视频',
             'ready': True, 'supported': True, 'steps': 20}]}))
    page.goto(base+'/desktop/index.html')
    page.wait_for_function('document.querySelector(".video-workflow-select").options.length === 3', timeout=8000)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="generation"]').click()
    engine = page.locator('.performance-engine')
    steps = page.locator('.steps-input')
    engine.select_option('compshare_h3')
    expect(engine).to_be_enabled()
    expect(steps).to_be_disabled()
    with page.expect_response(lambda r: r.url.endswith('/api/workflows')):
        page.evaluate('window.dispatchEvent(new Event("workflow-center-changed"))')
    expect(steps).to_be_disabled()
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="generation"]').click()
    engine.select_option('local')
    expect(engine).to_be_enabled()
    page.locator('.dock [data-target="workbench"]').click()
    expect(steps).to_be_enabled()
    steps.fill('27')
    expect(steps).to_have_value('27')
    output = ROOT/'outputs/video-steps-validation'
    output.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(output/f'{source}-local-unlocked.png'))
    assert not errors, errors
    assert not dialogs, dialogs
