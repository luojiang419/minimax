"""共享 Web 的地址复制、新图片交互和窗口适配，隔离 GPU。"""
import json
from pathlib import Path

import pytest

from app.browser_workbench import DEFAULTS
from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_browser_material_queue',)
ROOT = Path(__file__).resolve().parents[1]


def test_running_local_web_opens_log_folder(material_server):
    page, base, server, errors = material_server
    server.gate.set()
    page.route('**/api/workbench/bootstrap', lambda route: route.fulfill(json={
        'canManage': True, 'openLogDirectory': True, 'providers': [], 'settings': DEFAULTS}))
    command = '**/api/workbench/command/open_service_log'
    page.route(command, lambda route: route.fulfill(json=True))
    page.goto(base)
    expect(page.locator('.start-service')).to_have_text('运行中')
    button = page.get_by_role('button', name='打开日志', exact=True)
    expect(button).to_be_enabled()
    with page.expect_request(command) as requested:
        button.click()
    assert requested.value.method == 'POST'
    expect(page.locator('.service-log-dialog')).to_have_count(0)
    assert not errors, errors


@pytest.mark.parametrize('width', [1280, 820, 560, 390])
def test_web_api_address_copy_is_next_to_cache_and_responsive(material_server, width):
    page, base, server, errors = material_server
    server.gate.set()
    page.set_viewport_size({'width': width, 'height': 960})
    page.route('**/api/qwen/access', lambda route: route.fulfill(json={
        'lan_port': 7860, 'lan_addresses': ['192.168.0.24', '172.29.160.1']}))
    page.goto(base)
    address = page.get_by_role('combobox', name='本地 API 地址', exact=True)
    expect(address).to_have_value('http://192.168.0.24:7860', timeout=12000)
    assert address.locator('option').all_text_contents() == [
        'http://192.168.0.24:7860', 'http://172.29.160.1:7860', 'http://127.0.0.1:7860']
    assert page.locator('.settings-service-address').count() == 1
    assert page.locator('.service-prestart-comfy').count() == 0
    copy = page.locator('.service-copy-address')
    expect(copy).to_be_enabled()
    page.evaluate('navigator.clipboard.writeText=async value=>{window.copiedApi=value}')
    address.select_option('http://172.29.160.1:7860')
    copy.click()
    expect(page.locator('.service-copy-status')).to_have_text('已复制')
    assert page.evaluate('window.copiedApi') == 'http://172.29.160.1:7860'
    if width >= 820:
        cache = page.get_by_role('button', name='释放缓存', exact=True).bounding_box()
        copied = copy.bounding_box()
        assert copied['x'] > cache['x'] + cache['width']
        assert abs(copied['y']-cache['y']) < 5
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    output = ROOT/'outputs/service-policy-185'
    output.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(output/f'overview-{width}.png'))
    assert not errors, errors


def test_web_loads_current_release_and_new_image_workflow(material_server):
    page, base, server, errors = material_server
    server.gate.set()
    version = json.loads((ROOT/'desktop-workbench/package.json').read_text())['version']
    page.route('**/api/workbench/bootstrap', lambda route: route.fulfill(json={
        'canManage': False, 'providers': [], 'settings': dict(DEFAULTS, acceleration_mode='standard'),
        'version': version}))
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    page.goto(base)
    expect(page.locator('.brand-version')).to_contain_text(version)
    assert any(f'/assets/desktop-bridge.js?v={version}' in url for url in requests)
    assert any('/assets/studio/demo-runtime.js' in url for url in requests)
    expect(page.locator('.service-api-address')).to_have_value(base)
    page.locator('.dock [data-target="image"]').click()
    frame = page.frame_locator('.image-studio-frame')
    expect(frame.locator('#selectionCount')).to_have_text('已选 0 张')
    expect(frame.locator('[data-copy-prompt="rawPromptView"]')).to_have_count(1)
    frame.locator('#prompt-editor').fill('Web 同步后的新图片需求')
    frame.locator('#prompt-editor').press('Control+Enter')
    expect(frame.locator('#gallery [data-job-id="image-1"]')).to_be_visible()
    assert server.image_inputs[0]['optimize_prompt'] is True
    frame.locator('#prompt-editor').fill('继续准备下一条')
    expect(frame.locator('#generate')).to_be_enabled()
    assert not errors, errors
