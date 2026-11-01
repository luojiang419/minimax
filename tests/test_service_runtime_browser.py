"""桌面服务控制不应被辅助 GPU 环境拦截；不提交生成。"""
import threading
from http.server import ThreadingHTTPServer

import pytest

from tests.test_cloud_h3_browser import BRIDGE, ROOT, Handler, sync_playwright
from tests.test_dynamic_endpoints_browser import api_fixture


class ServiceHandler(Handler):
    def do_GET(self):
        if self.path != '/':
            return super().do_GET()
        bridge = BRIDGE + """<script>
        window.__pythonReady=true;
        window.__installFail=false;
        const serviceInvoke=window.__TAURI__.core.invoke;
        window.__TAURI__.core.invoke=async(command,args)=>{
          if (command==='service_endpoint') return {web_url:location.origin};
          if (command==='service_status') return {running:window.__serviceRunning,web_url:location.origin};
          if (command==='service_runtime_available') return window.__pythonReady;
          if (command==='aux_runtime_available') throw new Error('服务不应检查 CUDA');
          if (command==='install_service_runtime') {
            window.__commands.push(command);
            if (window.__installFail) throw new Error('测试安装失败');
            window.__pythonReady=true; return true;
          }
          if (['start_service','restart_service','stop_service'].includes(command)) {
            window.__commands.push(command);
            window.__serviceRunning=command!=='stop_service';
            return {status:{running:window.__serviceRunning,web_url:location.origin}};
          }
          return serviceInvoke(command,args);
        };
        </script>"""
        data = (ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8').replace('<head>', '<head>'+bridge, 1).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)


@pytest.mark.parametrize('scenario', ['existing-python', 'install', 'cancel', 'install-failed'])
def test_service_controls_without_cuda(scenario):
    server = ThreadingHTTPServer(('127.0.0.1', 0), ServiceHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1280, 'height':900})
            dialogs, errors = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            def handle_dialog(dialog):
                dialogs.append(dialog.message)
                dialog.dismiss() if scenario == 'cancel' else dialog.accept()
            page.on('dialog', handle_dialog)
            page.route('**/api/**', lambda route: api_fixture(route, [], []))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('.dock [data-target="overview"]').click()
            page.evaluate("([ready,fail])=>{window.__pythonReady=ready;window.__installFail=fail;window.__commands=[]}", [scenario=='existing-python', scenario=='install-failed'])
            page.locator('.start-service').click()
            if scenario in ('existing-python', 'install'):
                page.wait_for_function("window.__commands.includes('start_service')")
                page.locator('.restart-service').click()
                page.wait_for_function("window.__commands.includes('restart_service')")
                page.locator('.stop-service').click()
                page.wait_for_function("window.__commands.includes('stop_service')")
            else:
                page.wait_for_function("!document.querySelector('.start-service').disabled")
                assert 'start_service' not in page.evaluate('window.__commands')
            commands = page.evaluate('window.__commands')
            assert 'install_aux_runtime' not in commands
            if scenario=='existing-python':
                assert not dialogs
                assert 'install_service_runtime' not in commands
            else:
                assert len(dialogs)==(2 if scenario=='install-failed' else 1) and 'Python' in dialogs[0]
                assert ('install_service_runtime' in commands) == (scenario!='cancel')
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
