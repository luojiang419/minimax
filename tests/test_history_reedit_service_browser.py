"""历史任务重新编辑：动态端口、停止的服务与失败保护；不提交生成。"""
import json
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse

import pytest

from tests.test_cloud_h3_browser import BRIDGE, ROOT, Handler, sync_playwright
from tests.test_dynamic_endpoints_browser import FIRST, IMAGE, SECOND, api_fixture

WORK = {'id': 'history-reedit', 'status': 'done', 'mode': 'references',
        'prompt': '历史人物走向窗边', 'resolution': '0.2MP 16:9 - 608x352',
        'duration': 6, 'steps': 20, 'seed': 0, 'reference_images': ['h3_refs/person.png'],
        'output': '/outputs/history.mp4', 'output_available': True, 'created_at': 1}


class ReeditHandler(Handler):
    def do_GET(self):
        if self.path != '/':
            return super().do_GET()
        bridge = BRIDGE + '''<script>
        window.__apiBase=FIRST; window.__stopped=false; window.__startError=false;
        window.__starts=0;
        const reeditInvoke=window.__TAURI__.core.invoke;
        window.__TAURI__.core.invoke=async(command,args)=>{
          if(command==='service_endpoint')return {web_url:window.__apiBase};
          if(command==='service_status'){
            await new Promise(resolve=>setTimeout(resolve,window.__statusDelay||0));
            return {running:!window.__stopped,web_url:window.__apiBase};
          }
          if(command==='start_aux_service'){
            window.__starts++;
            if(window.__startError)throw new Error('测试启动失败');
            window.__stopped=false; window.__apiBase=SECOND;
            return {status:{running:true,web_url:window.__apiBase}};
          }
          if(command==='list_local_works')return {items:[WORK],total:1};
          return reeditInvoke(command,args);
        };
        </script>'''.replace('FIRST', json.dumps(FIRST)).replace('SECOND', json.dumps(SECOND)).replace('WORK', json.dumps(WORK))
        document = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
        data = document.replace('<head>', '<head>' + bridge, 1).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)


@pytest.mark.parametrize('scenario', ['dynamic', 'restart', 'stopped', 'start-failed', 'missing'])
def test_history_reedit_service(scenario):
    server = ThreadingHTTPServer(('127.0.0.1', 0), ReeditHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1280, 'height': 820})
            errors, dialogs, requests, submissions, references = [], [], [], [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.accept()))

            def api(route):
                path = urlparse(route.request.url).path
                if path.startswith('/api/reference-input/'):
                    references.append(route.request.url)
                    if scenario == 'missing':
                        return route.fulfill(status=404, json={'detail': '参考素材不存在'})
                    if route.request.url.startswith('http://127.0.0.1:7860/'):
                        return route.abort('connectionrefused')
                    return route.fulfill(body=IMAGE, content_type='image/png')
                if path == '/api/job-history':
                    return route.fulfill(json={'items': [WORK]})
                return api_fixture(route, requests, submissions)

            page.route('**/api/**', api)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function("document.querySelector('.settings-service-address').textContent.includes('47231')")
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('#creation-prompt-editor').fill('不能丢失的当前创作')
            page.locator('.asset-file-input').set_input_files(
                {'name': 'existing.png', 'mimeType': 'image/png', 'buffer': IMAGE})
            page.wait_for_function("document.querySelector('.asset-summary').textContent.includes('图片 1/9')")
            page.locator('.refresh-tasks').click()
            page.locator('.task-menu-trigger').first.wait_for()
            dialogs.clear()
            if scenario == 'restart':
                page.evaluate('window.__apiBase=' + json.dumps(SECOND))
            if scenario in ('stopped', 'start-failed'):
                page.evaluate("window.__stopped=true;window.__startError=" + str(scenario == 'start-failed').lower())
            page.locator('.task-menu-trigger').first.click()
            page.get_by_role('menuitem', name='重新编辑', exact=True).click()
            if scenario in ('start-failed', 'missing'):
                page.wait_for_function('document.querySelector(".workbench-subtitle").textContent.includes("操作失败")')
                assert page.locator('.work-prompt').input_value() == '不能丢失的当前创作'
                assert page.locator('.asset-file-input').evaluate("el=>el.closest('#minimax-plan').querySelector('.asset-summary').textContent").find('图片 1/9') >= 0
                assert page.locator('.asset-grid').inner_text().find('existing.png') >= 0
                assert len(dialogs) == 1 and '当前创作已保留' in dialogs[0]
                assert '请勿重复提交' not in dialogs[0]
            else:
                page.wait_for_function('document.querySelector(".work-prompt").value===' + json.dumps(WORK['prompt']), timeout=5000)
                assert page.locator('.duration-input').input_value() == '6'
                assert page.locator('.steps-input').input_value() == '20'
                assert page.locator('.seed-input').input_value() == '0'
                assert 'person.png' in page.locator('.asset-grid').inner_text()
                page.wait_for_function("document.querySelector('.asset-grid .asset img')?.naturalWidth > 0")
                assert not dialogs, dialogs
                expected_base = FIRST if scenario == 'dynamic' else SECOND
                assert references == [expected_base + '/api/reference-input/h3_refs/person.png']
                assert page.evaluate('window.__starts') == (1 if scenario == 'stopped' else 0)
                output = ROOT / '.tmp/history-reedit-204'
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output / f'{scenario}.png'))
            assert not submissions and page.evaluate('window.__submitted') is None
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
