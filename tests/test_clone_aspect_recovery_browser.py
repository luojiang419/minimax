"""克隆画幅离线可选、配置失败恢复与切换服务时的迟到响应。"""
from pathlib import Path
from urllib.parse import urlparse
import socket
import subprocess
import threading

import pytest

from app.h3_workflow import ALL_RESOLUTION_PRESETS
from tests.test_background_submission_browser import wait_routes
from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_background_submission_browser',)
ROOT = Path(__file__).resolve().parents[1]
NAMES = list(ALL_RESOLUTION_PRESETS)


def config(steps=17):
    return {'resolutions': NAMES, 'settings': {'depth_mode': 'portrait',
        'depth_model': 'small', 'steps': steps, 'seed': '', 'upscale': False}, 'models': {},
        'depth_models': [{'id': 'small', 'installed': True}]}


@pytest.mark.parametrize('failure', ['offline', 'http_error', 'timeout', 'invalid_response'])
def test_offline_aspects_and_config_recovery_preserve_edits(page, failure):
    current, base, errors = page
    attempts = []
    recovered = False

    def api(route):
        if urlparse(route.request.url).path == '/api/clone/config':
            attempts.append(route)
            if recovered:
                route.fulfill(json=config())
            elif failure == 'offline':
                route.abort('connectionrefused')
            elif failure == 'http_error':
                route.fulfill(status=503, json={'detail': '服务启动中'})
            elif failure == 'invalid_response':
                route.fulfill(json={'resolutions': ['未知预设'], 'settings': {}})
            else:
                pass  # 保留挂起请求，验证配置超时不阻塞恢复。
        else:
            route.fulfill(json={'items': [], 'paused': False})

    current.route('**/api/**', api)
    current.goto(base + '/clone-center/index.html')
    current.wait_for_function('window.__cloneState')
    assert current.locator('#resolution option').evaluate_all('els => els.map(el => el.value)') == NAMES
    assert current.locator('#resolution').input_value() == '0.2MP 16:9 - 608x352'
    current.locator('#parametersToggle').click()
    for aspect in ('21:9', '16:9', '4:3', '1:1', '3:4', '9:16'):
        current.locator('#resolutionAspect').select_option(aspect)
        assert current.locator('#resolutionSize option').count() > 1
    current.locator('#steps').fill('23')
    current.locator('#seed').fill('12345')
    current.locator('#upscale').check()
    current.locator('#parametersToggle').click()
    current.locator('#videoFile').set_input_files(str(ROOT / 'prototypes/clone-center/assets/sample.mp4'))
    expect(current.locator('#aspectHint')).to_contain_text('已匹配同画幅预设')
    selected = current.locator('#resolution').input_value()
    recovered = True
    expect(current.locator('#resolution option')).to_have_count(len(NAMES))
    current.wait_for_function('document.querySelector("#aspectHint").textContent.includes("已匹配")')
    # 等待真正的配置重读，不能把内置预设误计为恢复成功。
    current.wait_for_function('window.__cloneState.depthModels.length === 1', timeout=15000)
    assert len(attempts) >= 2
    expect(current.locator('#steps')).to_have_value('23')
    assert current.locator('#seed').input_value() == '12345'
    assert current.locator('#upscale').is_checked()
    assert current.locator('#resolution').input_value() == selected
    assert current.evaluate('window.__cloneState.sourceFile.name') == 'sample.mp4'
    output = ROOT / 'outputs/clone-aspect-recovery'
    output.mkdir(parents=True, exist_ok=True)
    current.locator('#parametersToggle').click()
    current.wait_for_function("!document.querySelector('#generationParameters').getAnimations().length")
    expect(current.locator('#generationParameters')).to_be_visible()
    current.screenshot(path=str(output / f'{failure}.png'))
    assert not errors, errors


def test_changed_service_discards_old_config_and_reloads(page):
    current, base, errors = page
    pending = []
    new_base = 'http://127.0.0.1:47232'

    def api(route):
        if urlparse(route.request.url).path == '/api/clone/config':
            if route.request.url.startswith(new_base):
                route.fulfill(json=config(37))
            else:
                pending.append(route)
        else:
            route.fulfill(json={'items': [], 'paused': False})

    current.route('**/api/**', api)
    current.goto(base + '/clone-center/index.html')
    wait_routes(current, pending, 1)
    current.evaluate("""apiBase => window.dispatchEvent(new MessageEvent('message', {
        source: window, data: {type:'cloud-h3-state', engine:'local', apiBase, jobs:[]}
    }))""", new_base)
    old = config(4)
    old['resolutions'] = ['0.2MP 16:9 - 608x352']
    pending[0].fulfill(json=old)
    expect(current.locator('#steps')).to_have_value('37', timeout=10000)
    assert current.locator('#resolution option').count() == len(NAMES)
    assert not errors, errors


def test_online_aspects_through_real_api_and_static_routes(tmp_path):
    import uvicorn
    from app.clone_depth_runtime import find_tool
    from app.server import app
    from tests.test_cloud_h3_browser import sync_playwright

    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    base = f'http://127.0.0.1:{listener.getsockname()[1]}'
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', lifespan='off'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
    thread.start()
    portrait = tmp_path / 'portrait.mp4'
    subprocess.run([str(find_tool(ROOT, 'ffmpeg')), '-v', 'error', '-y', '-f', 'lavfi',
        '-i', 'color=c=blue:s=144x256:r=24:d=2', '-c:v', 'libx264',
        '-pix_fmt', 'yuv420p', str(portrait)], check=True, capture_output=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            current = browser.new_page(viewport={'width': 1440, 'height': 960})
            errors, failed_scripts, mutations = [], [], []
            current.on('pageerror', lambda error: errors.append(str(error)))
            current.on('response', lambda response: failed_scripts.append(response.url)
                if response.status >= 400 and '.js' in response.url else None)
            current.on('request', lambda request: mutations.append(request.url)
                if request.method not in ('GET', 'HEAD', 'OPTIONS') else None)
            # 不拦截 API/脚本，必须由正式路由完整初始化。
            with current.expect_response(lambda response: '/api/clone/config' in response.url) as loaded:
                current.goto(base + '/clone-center/index.html')
            response = loaded.value
            assert response.status == 200
            live_config = response.json()
            expect(current.locator('#steps')).to_have_value(str(live_config['settings']['steps']))
            assert current.locator('#resolution option').evaluate_all('els => els.map(el => el.value)') == live_config['resolutions']
            for name, source, aspect in (
                ('landscape', ROOT / 'prototypes/clone-center/assets/sample.mp4', '16:9'),
                ('portrait', portrait, '9:16'),
            ):
                current.locator('#videoFile').set_input_files(str(source))
                expect(current.locator('#aspectHint')).to_contain_text(f'源视频约 {aspect} · 已匹配同画幅预设')
                expect(current.locator('#resolutionAspect')).to_have_value(aspect)
                if current.locator('#parametersToggle').get_attribute('aria-expanded') != 'true':
                    current.locator('#parametersToggle').click()
                current.wait_for_function("!document.querySelector('#generationParameters').getAnimations().length")
                output = ROOT / 'outputs/clone-aspect-recovery'
                output.mkdir(parents=True, exist_ok=True)
                current.screenshot(path=str(output / f'online-{name}.png'))
            assert not errors, errors
            assert not failed_scripts, failed_scripts
            assert not mutations, mutations
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
