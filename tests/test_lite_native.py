"""通过真实 WebView2 / Tauri IPC / Rust 转发验证 Lite；服务器只复制 CPU 样片。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import base64

import httpx
import pytest
from playwright.sync_api import sync_playwright

from app.lan_config import LanConfig
from tests.test_lan_collaboration import free_port, wait_for

ROOT = Path(__file__).resolve().parents[1]


def test_lite_native_delivery(tmp_path):
    executable = os.environ.get('MINIMAX_LITE_TEST_EXE')
    if not executable:
        pytest.skip('先构建 Lite 并设置 MINIMAX_LITE_TEST_EXE')
    server_root = tmp_path / 'server'
    client_root = tmp_path / 'client'
    destination = tmp_path / 'saved'
    destination.mkdir()
    LanConfig(server_root).save({'server_enabled': True, 'device_name': 'Lite测试服务器', 'access_code': '0007'})
    LanConfig(client_root).save({'works_directory': str(destination)})
    video = tmp_path / 'sample.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x315641:s=64x64:r=4',
                    '-t', '2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(video)], check=True)
    reference = tmp_path / 'reference.png'
    reference.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='))
    port, cdp = free_port(), int(os.environ.get('MINIMAX_LITE_CDP_PORT', free_port()))
    server_log = (tmp_path / 'server.log').open('w', encoding='utf-8')
    server = subprocess.Popen([sys.executable, str(ROOT / 'tests/lan_fixture_server.py'), str(server_root), str(port)],
                              env={**os.environ, 'MINIMAX_LAN_TEST_VIDEO': str(video), 'MINIMAX_LAN_PORT': '0'},
                              stdout=server_log, stderr=server_log)
    client = None
    errors = []
    try:
        wait_for(lambda: httpx.get(f'http://127.0.0.1:{port}/api/lan/info').status_code == 200)
        env = {**os.environ, 'MINIMAX_LITE_ROOT': str(client_root),
               'WEBVIEW2_USER_DATA_FOLDER': str(tmp_path / 'webview'),
               'WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS': f'--remote-debugging-port={cdp}'}
        client = subprocess.Popen([executable], env=env)
        wait_for(lambda: httpx.get(f'http://127.0.0.1:{cdp}/json/version').status_code == 200, seconds=30)
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{cdp}')
            page = browser.contexts[0].pages[0]
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.wait_for_selector('#connectionForm:visible')
            assert page.title() == 'MiniMax Studio Lite'
            for command in ['start_service', 'start_aux_service', 'local_assistant', 'chat_assistant_api']:
                result = page.evaluate('name=>window.__TAURI__.core.invoke(name).then(()=>false,()=>true)', command)
                assert result, command
            page.locator('#address').fill('https://8.8.8.8')
            page.locator('#code').fill('0007')
            page.locator('#connectionForm button[type=submit]').click()
            page.wait_for_function("document.querySelector('#notice').textContent.includes('局域网')")
            page.locator('#address').fill(f'http://127.0.0.1:{port}')
            page.locator('#connectionForm button[type=submit]').click()
            page.wait_for_selector('#generate:visible')
            page.locator('#prompt').fill('Lite 视频测试，直接使用此提示词')
            page.locator('#files').set_input_files(str(reference))
            page.locator('#submit').click()
            page.wait_for_function("document.querySelector('#tasks').textContent.includes('已保存到本机')", timeout=60000)
            assert list(destination.glob('*.mp4'))
            assert hashlib.sha256(list(destination.glob('*.mp4'))[0].read_bytes()).digest() == hashlib.sha256(video.read_bytes()).digest()
            page.locator('[data-kind=image]').click()
            page.locator('#prompt').fill('Lite 图片测试，不启用优化')
            page.locator('#submit').click()
            wait_for(lambda: list(destination.glob('*.png')), seconds=60)
            page.locator('[data-page=works]').click()
            page.wait_for_selector('.work img')
            assert page.locator('.work video').count() == 1
            page.wait_for_function("document.querySelector('.work img').naturalWidth===1 && document.querySelector('.work video').readyState>=2")
            page.locator('.work video').evaluate('video=>{window.liteTestVideo=video;video.loop=true;return video.play()}')
            page.wait_for_timeout(3000)
            assert page.evaluate("document.querySelector('.work video')===window.liteTestVideo && !window.liteTestVideo.paused")
            page.screenshot(path=str(tmp_path / 'lite-works.png'), full_page=True)
            page.locator('[data-page=server]').click()
            page.screenshot(path=str(tmp_path / 'lite-server.png'), full_page=True)
            page.locator('#disconnect').click()
            page.wait_for_function("document.querySelector('#connection').textContent==='未连接服务器'")
            page.locator('[data-page=works]').click()
            assert page.locator('.work img').count() == 1
            page.reload()
            page.wait_for_selector('#connectionForm:visible')
            page.locator('[data-page=works]').click()
            page.wait_for_selector('.work img')
            assert page.locator('.work video').count() == 1
            assert not list(client_root.glob('runtime/python'))
            events = httpx.get(f'http://127.0.0.1:{port}/test/events').json()
            assert not any('assistant' in event['type'] or event['type']=='chat' for event in events)
            assert not errors, errors
    finally:
        if client and client.poll() is None:
            client.terminate()
            client.wait(timeout=15)
        server.terminate()
        server.wait(timeout=15)
        server_log.close()
