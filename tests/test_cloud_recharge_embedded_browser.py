"""充值全屏页在实际工作台 iframe 中不被顶栏或 Dock 遮挡。"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright
from tests.test_cloud_h3_browser import BRIDGE

RESPONSES={
    '/auth/refresh':{'access_token':'access','refresh_token':'refresh'},
    '/me':{'id':'user','name':'用户','email':'user@example.com','role':'user'},
    '/wallet':{'available':50,'reserved':0},'/recharge-orders':[],
    '/wallet/entries?kind=gift':[],'/jobs':[],'/support/tickets':[],
    '/health':{'upstream_mode':'mock','payment_ready':True},
    '/pricing':{'max_recharge_yuan':3419,'max_custom_recharge_yuan':500,'points_per_yuan':50,
                'recharge_packages':[{'amount_cents':990,'points':500}]},
}
MOCK="""<script>
localStorage.setItem('minimax-platform-auto-login','true');
const originalInvoke=window.__TAURI__.core.invoke;
window.__TAURI__.core.invoke=async(name,args={})=>{
  if(name==='platform_service_config')return {base_url:'https://115.231.35.105:8443'};
  if(name==='platform_load_refresh_token')return 'saved';
  if(name==='platform_load_login')return null;
  if(name==='platform_http')return {status:200,body:RESPONSES[args.path]||{}};
  return originalInvoke(name,args);
};
</script>""".replace('RESPONSES',json.dumps(RESPONSES,ensure_ascii=False))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(ROOT),**kwargs)

    def log_message(self,*_args):pass

    def do_GET(self):
        if self.path=='/desktop-workbench/src/index.html':
            data=(ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8').replace('<head>','<head>'+BRIDGE+MOCK,1).encode()
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers();self.wfile.write(data)
        else:super().do_GET()


def main():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1280,'height':820})
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/desktop-workbench/src/index.html')
            page.locator('[data-run-mode="cloud"]').click()
            frame=page.frame_locator('.platform-shell')
            frame.get_by_role('heading',name='云端概览').wait_for()
            frame.locator('[data-action="recharge"]').first.click()
            frame.get_by_role('heading',name='充值积分').wait_for()
            page.wait_for_function("document.querySelector('#minimax-plan').classList.contains('platform-recharge-active')")
            for width,height in [(1280,820),(1000,720),(560,520)]:
                page.set_viewport_size({'width':width,'height':height})
                assert page.locator('.app .dock').is_hidden()
                box=page.locator('.platform-shell').bounding_box()
                assert abs(box['y'])<1 and abs(box['height']-height)<1,box
                assert frame.locator('[data-action="show-payment"]').evaluate('el=>{const r=el.getBoundingClientRect();return r.bottom<=innerHeight&&r.height>=58}')
            frame.locator('[data-action="show-payment"]').click()
            frame.get_by_role('button',name='充值确认',exact=True).wait_for()
            assert frame.locator('[data-action="submit-order"]').evaluate('el=>{const r=el.getBoundingClientRect();return r.bottom<=innerHeight&&r.height>=58}')
            page.screenshot(path=str(ROOT/'.tmp/recharge-embedded-560.png'))
            page.set_viewport_size({'width':1280,'height':820})
            page.screenshot(path=str(ROOT/'.tmp/recharge-embedded-1280.png'))
            frame.locator('[data-action="leave-recharge"]').click()
            page.wait_for_function("!document.querySelector('#minimax-plan').classList.contains('platform-recharge-active')")
            assert page.locator('.app .dock').is_visible()
            assert not errors,errors
            browser.close()
    finally:server.shutdown()


if __name__=='__main__':main()
