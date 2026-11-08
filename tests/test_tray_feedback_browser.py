"""托盘原生事件应更新页面进度，并在停止后恢复正确控制状态。"""
import threading
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect

from tests.test_cloud_h3_browser import BRIDGE, ROOT, Handler, sync_playwright
from tests.test_dynamic_endpoints_browser import api_fixture


class TrayHandler(Handler):
    def do_GET(self):
        if self.path != '/':
            return super().do_GET()
        bridge = BRIDGE + """<script>
        window.__serviceRunning=true;window.__serviceListeners={};
        window.__TAURI__.event={listen:async(name,callback)=>{window.__serviceListeners[name]=callback;return()=>{};}};
        const trayInvoke=window.__TAURI__.core.invoke;
        window.__TAURI__.core.invoke=async(name,args)=>{
          if(name==='service_endpoint'||name==='service_status')return {running:window.__serviceRunning,web_url:location.origin};
          return trayInvoke(name,args);
        };
        </script>"""
        data=(ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8').replace('<head>','<head>'+bridge,1).encode()
        self.send_response(200)
        self.send_header('Content-Type','text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)


def test_tray_progress_and_stopped_feedback():
    server=ThreadingHTTPServer(('127.0.0.1',0),TrayHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page()
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.route('**/api/**',lambda route:api_fixture(route,[],[]))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('.dock [data-target="overview"]').click()
            expect(page.locator('.stop-service')).to_be_enabled()
            page.evaluate("window.__serviceListeners['service-operation-state']({payload:{running:true,message:'正在停止本地服务…'}})")
            expect(page.locator('.hero-status p')).to_contain_text('正在停止')
            expect(page.locator('.stop-service')).to_be_disabled()
            expect(page.locator('.restart-service')).to_be_disabled()
            page.evaluate("window.__serviceRunning=false;window.__serviceListeners['service-operation-state']({payload:{running:false,ok:true,message:'已停止'}})")
            expect(page.locator('.start-service')).to_be_enabled()
            expect(page.locator('.stop-service')).to_be_disabled()
            expect(page.locator('.hero-status strong')).to_have_text('MiniMax H3 已停止')
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
