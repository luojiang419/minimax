"""图片转视频的重启恢复、批次原子性与来源切换；不提交生成。"""
import json
import threading
import time
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse

import pytest

from tests.test_dynamic_endpoints_browser import (
    FIRST,
    IMAGE,
    ROOT,
    SECOND,
    api_fixture,
    sync_playwright,
)
from tests.test_history_reedit_service_browser import ReeditHandler

IDS = ['a' * 32, 'b' * 32]


class HandoffHandler(ReeditHandler):
    def do_GET(self):
        if urlparse(self.path).path == '/demo-runtime.js':
            source = (ROOT / 'desktop-workbench/src/demo-runtime.js').read_text(encoding='utf-8')
            source += '''\nwindow.__handoffTools={
              node(base){nodeEnabled=true;API=base;runtime.settings.generation_engine='local';},
              theme:sendImageStudioTheme,persist:persistAssistantProviders
            };'''
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript; charset=utf-8')
            self.end_headers()
            self.wfile.write(source.encode())
            return
        super().do_GET()


@pytest.mark.parametrize('scenario', [
    'stable', 'stopped', 'restart-port', 'restart-same-port', 'temporary-http',
    'body-failed', 'missing', 'start-failed', 'unreachable', 'node-changed', 'mode-changed', 'slow-status', 'pending',
])
def test_image_video_import_recovery(scenario):
    server = ThreadingHTTPServer(('127.0.0.1', 0), HandoffHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1440, 'height':1000})
            dialogs, errors, reads, submissions, requests = [], [], [], [], []
            page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.accept()))
            page.on('pageerror', lambda error: errors.append(str(error)))
            active = False

            def api(route):
                nonlocal active
                request = route.request
                path = urlparse(request.url).path
                if path == '/api/image-studio/images':
                    return route.fulfill(json={'images':[
                        {'id':item, 'url':f'/api/image-studio/images/{item}/file',
                         'width':32, 'height':32, 'created_at':100-index, 'prompt':'测试图片'}
                        for index, item in enumerate(IDS)]})
                if path.startswith('/api/image-studio/images/') and path.endswith('/file'):
                    if active and request.resource_type == 'fetch':
                        reads.append(request.url)
                        if scenario in ('stopped', 'start-failed') and page.evaluate('window.__stopped'):
                            return route.abort('connectionrefused')
                        if scenario == 'missing' and IDS[1] in path:
                            return route.fulfill(status=404, json={'detail':'已删除'})
                        if scenario == 'node-changed' and len(reads) == 1:
                            page.evaluate('window.__handoffTools.node(' + json.dumps(SECOND) + ')')
                        if scenario == 'mode-changed' and len(reads) == 1:
                            page.evaluate('window.__handoffTools.node(' + json.dumps(FIRST) + ')')
                        if scenario in ('restart-port', 'body-failed') and len(reads) == 1:
                            page.evaluate('window.__apiBase=' + json.dumps(SECOND))
                            if scenario == 'body-failed':
                                return route.fulfill(body=IMAGE, content_type='image/png')
                            return route.abort('connectionrefused')
                        if scenario == 'restart-same-port' and len(reads) == 1:
                            return route.abort('connectionrefused')
                        if scenario == 'temporary-http' and len(reads) == 1:
                            return route.fulfill(status=503)
                        if scenario == 'unreachable':
                            return route.abort('connectionrefused')
                    return route.fulfill(body=IMAGE, content_type='image/png')
                return api_fixture(route, requests, submissions)

            page.route('**/api/**', api)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function("typeof window.__handoffTools==='object'")
            assert page.evaluate("window.__commands.filter(name=>name==='save_assistant_providers').length") == 0
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('.prompt-editor-wrap .reference-editor').fill('保留当前视频草稿')
            page.locator('.asset-file-input').set_input_files(
                {'name':'existing.png', 'mimeType':'image/png', 'buffer':IMAGE})
            page.wait_for_function("document.querySelector('.asset-summary').textContent.includes('图片 1/9')")
            if scenario == 'node-changed':
                page.evaluate('window.__handoffTools.node(' + json.dumps(FIRST) + ')')
            page.locator('.dock [data-target="image"]').click()
            frame = page.frame_locator('.image-studio-frame')
            frame.locator('#useVideo:not([disabled])').wait_for()
            frame.locator('#gallery [data-image-id]').nth(1).click(modifiers=['Control'])
            if scenario in ('stopped', 'start-failed'):
                page.evaluate('window.__stopped=true;window.__startError=' + json.dumps(scenario == 'start-failed'))
            if scenario == 'restart-same-port':
                # 模拟同端口重新就绪，恢复启动仍使用原地址。
                page.evaluate('''() => {
                  Object.defineProperty(window,'__apiBase',{get:()=>FIRST,set:()=>{}});
                }'''.replace('FIRST', json.dumps(FIRST)))
            if scenario == 'body-failed':
                page.evaluate('''() => {
                  const original=window.fetch;let failed=false;
                  window.fetch=async(...args)=>{
                    const response=await original(...args);
                    if(!failed&&String(args[0]).includes('/images/')){
                      failed=true;response.blob=async()=>{throw new TypeError('body stream interrupted');};
                    }
                    return response;
                  };
                }''')
            if scenario == 'slow-status':
                # 模拟完整桌面诊断耗时；正常素材读取不应等待该诊断。
                page.evaluate('window.__statusDelay=5000')
            if scenario == 'pending':
                page.evaluate('''() => {
                  const original=window.fetch;window.__pendingReads=[];
                  window.fetch=(url,options)=>String(url).includes('/images/')
                    ? new Promise((resolve,reject)=>window.__pendingReads.push(()=>original(url,options).then(resolve,reject)))
                    : original(url,options);
                }''')
            active = True
            started = time.perf_counter()
            frame.locator('#useVideo').click()
            if scenario == 'pending':
                page.wait_for_function('window.__pendingReads.length===2')
                assert page.locator('[data-page="workbench"]').evaluate("el=>el.classList.contains('is-active') || el.classList.contains('active')")
                assert page.locator('.generate').is_disabled()
                assert page.locator('.reference-asset').count() == 1
                # 导入未完成时切换编辑模式仍禁用，完成后按当前模式重新校验。
                modes = page.locator('.editor-mode-slot [data-ie-scope=video]')
                for target in ('segments', 'single', 'batch', 'single'):
                    modes.locator(f'[data-ie-mode={target}]').click()
                    assert page.locator('.generate').is_disabled()
                frame.locator('#useVideo').evaluate('button=>button.click()')
                page.wait_for_timeout(100)
                assert page.evaluate('window.__pendingReads.length') == 2
                page.evaluate('window.__pendingReads.forEach(release=>release())')
            failed = scenario in ('missing', 'start-failed', 'unreachable', 'node-changed', 'mode-changed')
            if failed:
                page.wait_for_function("document.querySelector('.workbench-subtitle').textContent.includes('图片导入失败')")
                assert page.locator('.reference-asset').count() == 1
                assert len(dialogs) == 1 and '未提交视频生成任务' in dialogs[0]
                assert '请勿重复提交' not in dialogs[0] and '任务记录已保留' not in dialogs[0]
                if scenario == 'missing':
                    assert '不存在' in dialogs[0] and len(reads) == 2
                if scenario == 'start-failed':
                    assert len(reads) == 2
                if scenario == 'unreachable':
                    assert len(reads) == 4 and page.evaluate('window.__starts') == 1
                if scenario in ('node-changed', 'mode-changed'):
                    assert len(reads) == 2 and page.evaluate('window.__starts') == 0
            else:
                page.wait_for_function("document.querySelectorAll('.reference-asset').length===3")
                page.wait_for_function("[...document.querySelectorAll('.reference-asset img')].every(img=>img.naturalWidth>0)")
                assert not dialogs, dialogs
                assert page.evaluate('window.__starts') == (0 if scenario in ('stable', 'slow-status', 'pending') else 1)
                assert page.locator('.generate').is_enabled()
                if scenario == 'slow-status':
                    assert time.perf_counter() - started < 2
                    # 启动时不清空共享助手；用户显式清空仍可保存。
                    page.evaluate('window.__handoffTools.persist([])')
                    assert page.evaluate("window.__commands.filter(name=>name==='save_assistant_providers').length") == 1
                if scenario in ('restart-port', 'body-failed', 'temporary-http', 'stopped'):
                    assert reads[-1].startswith(SECOND)
                if scenario == 'restart-same-port':
                    assert len(reads) == 4 and all(url.startswith(FIRST) for url in reads)
                if scenario == 'restart-port':
                    output = ROOT / '.tmp/image-video-207'
                    output.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(output / 'recovered.png'))
            assert page.locator('.work-prompt').input_value() == '保留当前视频草稿'
            assert not submissions and page.evaluate('window.__submitted') is None
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
