"""通过真实 WebView2 / Tauri IPC / Rust 转发验证 Lite；服务器只复制 CPU 样片。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import socket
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
    LanConfig(server_root).save({'server_enabled': False, 'device_name': 'Lite测试服务器', 'access_code': '0007'})
    LanConfig(client_root).save({'works_directory': str(destination)})
    (server_root/'config/assistant-settings.json').write_text('{"enabled":false}',encoding='utf-8')
    video = tmp_path / 'sample.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x315641:s=64x64:r=4',
                    '-t', '2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(video)], check=True)
    reference = tmp_path / 'reference.png'
    reference.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='))
    port, cdp = free_port(), int(os.environ.get('MINIMAX_LITE_CDP_PORT', free_port()))
    discovery=free_port(socket.SOCK_DGRAM)
    server_log = (tmp_path / 'server.log').open('w', encoding='utf-8')
    server = subprocess.Popen([sys.executable, str(ROOT / 'tests/lite_full_fixture_server.py'), str(server_root), str(port)],
                              env={**os.environ, 'MINIMAX_LAN_TEST_VIDEO': str(video), 'MINIMAX_LAN_PORT': '0','MINIMAX_LAN_DISCOVERY_PORT':str(discovery)},
                              stdout=server_log, stderr=server_log)
    client = None
    errors = []
    try:
        wait_for(lambda: httpx.get(f'http://127.0.0.1:{port}/api/lan/info').status_code == 200)
        env = {**os.environ, 'MINIMAX_LITE_ROOT': str(client_root),'MINIMAX_LAN_DISCOVERY_PORT':str(discovery),
               'WEBVIEW2_USER_DATA_FOLDER': str(tmp_path / 'webview'),
               'WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS': f'--remote-debugging-port={cdp}'}
        client = subprocess.Popen([executable], env=env)
        wait_for(lambda: httpx.get(f'http://127.0.0.1:{cdp}/json/version').status_code == 200, seconds=30)
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{cdp}')
            page = browser.contexts[0].pages[0]
            if os.environ.get('MINIMAX_LITE_TEST_SOURCE'):
                def source_asset(route):
                    from urllib.parse import urlsplit,unquote
                    asset=ROOT/'desktop-workbench/lite-dist'/unquote(urlsplit(route.request.url).path.lstrip('/'))
                    if asset.is_file():route.fulfill(path=str(asset))
                    else:route.continue_()
                page.route('http://tauri.localhost/**',source_asset)
                page.reload()
            page.on('pageerror', lambda error: (errors.append(str(error)),print('页面异常:',error,flush=True)))
            page.wait_for_selector('.lite-connect:visible')
            assert page.locator('.lite-connect [data-update]').is_visible()
            update_settings = page.evaluate("window.__TAURI_INTERNALS__.invoke('get_update_settings')")
            assert update_settings['releaseUrl'].endswith('/updates/lite/latest.json')
            assert update_settings['policy'] in ('automatic', 'manual', 'disabled')

            assert page.locator('.lite-device').filter(has_text='Lite测试服务器').count()==0
            httpx.post(f'http://127.0.0.1:{port}/api/lan/local/settings',json={'server_enabled':True}).raise_for_status()
            page.locator('.lite-device').filter(has_text='Lite测试服务器').wait_for(timeout=15000)
            for command in ['start_service','start_aux_service','local_assistant','chat_assistant_api']:
                assert page.evaluate('name=>window.__TAURI_INTERNALS__.invoke(name).then(()=>false,()=>true)', command)
            page.screenshot(path=str(tmp_path/'lite-discovery-found.png'),full_page=True)
            page.locator('.lite-device').filter(has_text='Lite测试服务器').click()
            assert page.locator('.lite-connect [name=address]').input_value().startswith('http://')
            page.locator('.lite-connect [name=code]').fill('0007')
            page.locator('.lite-connect [type=submit]').click()
            page.wait_for_selector('.lite-connect',state='hidden',timeout=45000)
            try:
                page.wait_for_function("Boolean(window.MinimaxLite?.ready)",timeout=45000)
            except Exception:
                print('连接窗口状态:',page.locator('.lite-connect').inner_text(),flush=True)
                print('当前原生状态:',page.evaluate("window.__TAURI__.core.invoke('lan_client_state').then(s=>({error:s.server_error,discovery:s.discovery_error,server:s.server}))"),flush=True)
                page.screenshot(path=str(tmp_path/'connection-failure.png'),full_page=True)
                raise
            assert page.locator('.dock [data-target]').count()==5
            if os.environ.get('MINIMAX_LITE_DISCOVERY_ONLY'):
                assert page.evaluate("window.MinimaxLan.server.device_name")=='Lite测试服务器'
                page.screenshot(path=str(tmp_path/'lite-discovery-connected.png'),full_page=True)
                assert not errors,errors
                return
            for name in ['overview','image','workbench','works','settings']:
                page.locator(f'.dock [data-target="{name}"]').click()
                page.wait_for_selector(f'[data-page="{name}"].active',timeout=10000)
            page.locator('[data-setting=update]').click()
            assert page.locator('[data-setting-pane=update]').is_visible()
            assert page.locator('.update-check').is_visible()
            page.locator('[data-setting=works-storage]').click()
            storage=page.locator('[data-setting-pane=works-storage]')
            assert storage.locator('[data-pick-storage]').is_visible()
            assert storage.locator('[data-open-storage]').is_visible()
            page.wait_for_function("expected=>document.querySelector('[data-setting-pane=works-storage] [name=works_directory]').value===expected",arg=str(destination))
            destination=destination/'selected';destination.mkdir()
            storage.locator('[name=works_directory]').fill(str(destination))
            storage.locator('[data-save-storage]').click()
            page.wait_for_function("document.querySelector('[data-setting-pane=works-storage] [role=status]').textContent.includes('保存成功')")
            assert page.evaluate("window.MinimaxLite.invoke('get_panel_settings').then(s=>s.download_directory)")==str(destination)
            mirrored=page.evaluate("window.MinimaxLite.invoke('sync_batch_archive',{baseUrl:window.MinimaxLite.apiBase,batchId:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'})")
            assert Path(mirrored['path']).is_relative_to(destination)
            assert (Path(mirrored['path'])/'批次信息.json').is_file()
            page.screenshot(path=str(tmp_path/'lite-storage.png'),full_page=True)
            page.locator('.dock [data-target=workbench]').click()
            page.locator('[data-work-mode=keyframes]').click()
            page.locator('#creation-prompt-editor').fill('完整 Lite 视频测试')
            page.locator('.generate').click()
            wait_for(lambda:list(destination.glob('*.mp4')),seconds=60)
            assert hashlib.sha256(list(destination.glob('*.mp4'))[0].read_bytes()).digest()==hashlib.sha256(video.read_bytes()).digest()
            page.locator('.dock [data-target=image]').click()
            image=page.frame_locator('.image-studio-frame')
            image.locator('#prompt-editor').fill('完整 Lite 图片测试')
            image.locator('#generate').click()
            wait_for(lambda:list(destination.glob('*.png')),seconds=60)
            page.locator('.dock [data-target=workbench]').click()
            page.locator('.film-toolbox-trigger').hover()
            page.locator('[data-tool-target=ai-set]').click()
            scene=page.frame_locator('.ai-set-frame')
            scene.locator('[data-action=export-video]').wait_for(timeout=45000)
            page.locator('.dock [data-target=workbench]').click()
            page.screenshot(path=str(tmp_path/'lite-full-workbench.png'),full_page=True)
            data=base64.b64encode(video.read_bytes()).decode()
            result=page.evaluate("""async data=>{
              const blob=await(await fetch('data:video/mp4;base64,'+data)).blob();
              const file=new File([blob],'source.mp4',{type:'video/mp4'});
              window.VideoEncoder=undefined;window.VideoDecoder=undefined;
              const shots=await window.MinimaxLite.detectShots({file,duration:2},{mode:'fast'});
              const clip=await window.MinimaxLite.processVideo(file,{start:0,end:2});
              return {shots,clip:clip.size};
            }""",data)
            assert len(result['shots']['shots'])==1 and result['clip']>100
            page.locator('.dock [data-target=works]').click()
            page.wait_for_selector('.work-grid article, .works-grid article, .work-card',timeout=30000)
            page.screenshot(path=str(tmp_path/'lite-full-works.png'),full_page=True)
            assert not list(client_root.glob('runtime/python'))
            assert not errors,errors
    except Exception:
        print('页面异常汇总:',errors,flush=True)
        try:
            print(page.locator('body').inner_text()[-2500:],flush=True)
            page.screenshot(path=str(tmp_path/'failure.png'),full_page=True)
        except Exception:pass
        raise
    finally:
        if client and client.poll() is None:
            client.terminate()
            client.wait(timeout=15)
        server.terminate()
        server.wait(timeout=15)
        server_log.close()
