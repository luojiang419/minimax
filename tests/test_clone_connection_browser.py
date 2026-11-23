"""服务停止后进入克隆中心：等待启动、失败重试与云端隔离。"""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from tests.test_cloud_h3_browser import BRIDGE, ROOT, Handler, sync_playwright
from tests.test_dynamic_endpoints_browser import api_fixture


class ConnectionHandler(Handler):
    def do_GET(self):
        if self.path != '/':
            return super().do_GET()
        bridge = BRIDGE + '''<script>
        window.__starts=0;window.__releaseStart=false;window.__startError=false;
        const originalInvoke=window.__TAURI__.core.invoke;
        window.__TAURI__.core.invoke=async(command,args)=>{
          const status=()=>({running:window.__serviceRunning,web_url:location.origin});
          if(command==='service_status'||command==='service_endpoint')return status();
          if(command==='get_panel_settings')return {...await originalInvoke(command,args),compute_node_enabled:window.__nodeMode,compute_node_address:location.origin};
          if(command==='service_runtime_available')return true;
          if(command==='start_aux_service'){
            window.__starts++;
            if(window.__startError)throw new Error('测试启动失败');
            while(!window.__releaseStart)await new Promise(resolve=>setTimeout(resolve,20));
            window.__serviceRunning=true;
            return {status:status()};
          }
          return originalInvoke(command,args);
        };
        </script>'''
        scenario = self.server.scenario
        bridge += '<script>window.__engine='+json.dumps('compshare_h3' if scenario == 'cloud' else 'local')+';window.__nodeMode='+str(scenario == 'node').lower()+';window.__serviceRunning='+str(scenario == 'running').lower()+';window.__startError='+str(scenario == 'retry').lower()+';</script>'
        document = (ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8')
        data = document.replace('<head>', '<head>'+bridge, 1).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.mark.parametrize('scenario', ['restored', 'stopped', 'running', 'retry', 'cloud', 'node'])
def test_clone_waits_for_service_before_loading_frame(scenario):
    server = ThreadingHTTPServer(('127.0.0.1', 0), ConnectionHandler)
    server.scenario = scenario
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1280, 'height':820})
            errors, requests, submissions = [], [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: dialog.accept())
            page.route('**/api/**', lambda route: api_fixture(route, requests, submissions))
            page.add_init_script("localStorage.setItem('minimax.clone-center.mode.v1','smart')")
            if scenario == 'restored':
                page.add_init_script("localStorage.setItem('minimax-page','clone')")
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            if scenario != 'restored':
                page.locator('.dock [data-target=clone]').click()
            frame = page.locator('.clone-center-frame')
            if scenario in ('restored', 'stopped', 'retry'):
                page.wait_for_function('window.__starts===1')
                assert frame.get_attribute('src') is None
                assert page.locator('.clone-service-hint').is_visible()
                if scenario == 'retry':
                    page.locator('.clone-service-retry').wait_for(state='visible')
                    assert page.locator('.clone-service-hint').inner_text().find('测试启动失败') >= 0
                    page.evaluate('window.__startError=false;window.__releaseStart=true')
                    page.locator('.clone-service-retry').click()
                else:
                    page.evaluate('window.__releaseStart=true')
            child = page.frame_locator('.clone-center-frame')
            child.locator('#videoDrop').wait_for(state='visible')
            assert page.locator('.clone-service-hint').is_hidden()
            assert page.evaluate('window.__starts') == {'restored':1, 'stopped':1, 'running':0, 'retry':2, 'cloud':0, 'node':0}[scenario]
            assert not submissions
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
