"""Cloud navigation exposes the existing generation and clone pages."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(ROOT/'desktop-workbench/src'),**kwargs)
    def log_message(self,*_args): pass

def main():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            context=browser.new_context(viewport={'width':1220,'height':800})
            context.add_init_script('''
              const animate=Element.prototype.animate; window.__motionEntries=[];
              Element.prototype.animate=function(frames,options){window.__motionEntries.push({id:this.id,easing:options.easing});return animate.call(this,frames,options)};
              localStorage.setItem('minimax-platform-auto-login','true');
              window.addEventListener('message',event=>{if(event.data?.type==='platform-open')window.__opened=event.data.page});
              window.__TAURI__={core:{invoke:async(name,args={})=>{
                if(name==='platform_service_config')return {base_url:'https://115.231.35.105:8443'};
                if(name==='platform_load_refresh_token')return 'saved';
                if(name==='platform_load_login')return null;
                if(name==='platform_http'&&args.path==='/wallet')window.__walletReads=(window.__walletReads||0)+1;
                if(name==='platform_http')return {status:200,body:({
                  '/auth/refresh':{access_token:'access',refresh_token:'refresh'},
                  '/me':{id:'user',name:'user',email:'user@example.com',role:'user'},
                  '/wallet':{available:50,reserved:0},
                  '/recharge-orders':[], '/wallet/entries?kind=gift':[], '/jobs':[], '/support/tickets':[],
                  '/health':{upstream_mode:'real',payment_ready:true},
                  '/pricing':{max_recharge_yuan:3419,points_per_yuan:50,recharge_packages:[
                    {amount_cents:990,points:500},{amount_cents:1880,points:1100},{amount_cents:7410,points:4500},
                    {amount_cents:18810,points:12000},{amount_cents:37810,points:25000},
                    {amount_cents:151810,points:105000},{amount_cents:341810,points:238000}
                  ]}
                })[args.path]||{}};
                return null;
              }}};
            ''')
            page=context.new_page()
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/cloud-mode/index.html')
            page.get_by_role('heading',name='云端概览').wait_for()
            assert page.evaluate("window.WorkbenchMotion && __motionEntries.some(x=>x.id==='main'&&x.easing==='cubic-bezier(.22,1,.36,1)')")
            assert page.locator('#dock button').count()==5
            for key in ('workbench','clone','works'):
                button=page.locator(f'#dock [data-open="{key}"]')
                assert button.is_visible(),key
                button.click()
                page.wait_for_function(f'window.__opened==="{key}"')
            page.locator('[data-page="tasks"]').first.click()
            assert page.get_by_role('dialog').get_by_role('heading',name='云端任务').is_visible()
            assert page.get_by_role('heading',name='云端概览').is_visible()
            layer=page.locator('.modal-backdrop').element_handle()
            before=page.evaluate('({reads:__walletReads,motions:__motionEntries.length})')
            page.evaluate("window.postMessage({type:'platform-sync'},'*')")
            page.wait_for_function('(reads)=>window.__walletReads>reads',arg=before['reads'])
            assert page.locator('.modal-backdrop').evaluate('(el,previous)=>el===previous',layer)
            assert page.evaluate('__motionEntries.length')==before['motions']
            page.locator('.list-modal [data-close]').click()
            assert page.locator('.modal-backdrop').evaluate('el=>el.inert')
            page.wait_for_function("!document.querySelector('.modal-backdrop')")
            page.locator('[data-page="orders"]').first.click()
            assert page.get_by_role('dialog').get_by_role('heading',name='充值中心').is_visible()
            assert page.get_by_role('heading',name='云端概览').is_visible()
            page.locator('.list-modal [data-close]').click()
            page.locator('[data-action="recharge"]').first.click()
            page.locator('[role="dialog"]').wait_for(state='detached')
            assert page.locator('[role="dialog"]').count()==0
            assert page.locator('#dock button').count()==0
            for width,height in [(1220,800),(560,720),(1000,520)]:
                page.set_viewport_size({'width':width,'height':height})
                assert page.locator('[data-action="show-payment"]').evaluate('el=>{const r=el.getBoundingClientRect();return r.height>=58&&r.bottom<=innerHeight&&r.right<=innerWidth}')
            page.set_viewport_size({'width':1220,'height':800})
            assert page.locator('.package-grid button').count()==7
            assert page.locator('[data-action="show-payment"]').is_visible()
            assert page.locator('.payment-card').count()==0
            assert page.locator('[data-action="leave-recharge"]').is_visible()
            page.locator('[data-package-cents="990"]').click()
            assert page.locator('#amount').input_value()=='9.90'
            assert '500 积分' in page.locator('#rechargeQuote').inner_text()
            page.locator('[data-package-cents="341810"]').click()
            assert page.locator('#amount').input_value()=='3418.10'
            assert page.locator('[data-action="show-payment"]').is_enabled()
            page.locator('[data-package-cents="1880"]').click()
            assert page.locator('#amount').input_value()=='18.80'
            assert '1,100 积分' in page.locator('#rechargeQuote').inner_text()
            page.locator('#amount').fill('18.81')
            assert not page.locator('[data-action="show-payment"]').is_enabled()
            page.locator('[data-amount="10"]').click()
            assert page.locator('#amount').input_value()=='10'
            assert page.locator('[data-action="show-payment"]').is_enabled()
            page.locator('[data-action="show-payment"]').click()
            assert page.locator('.payment-card').count()==2
            assert page.locator('.payment-actions [data-action="submit-order"]').is_visible()
            assert page.locator('.payment-actions [data-action="cancel-payment"]').is_visible()
            assert page.get_by_role('button',name='充值确认',exact=True).is_visible()
            assert page.locator('[data-action="submit-order"]').evaluate("el=>getComputedStyle(el).animationName")=='recharge-breathe'
            for width,height in [(1220,800),(560,720),(1000,520)]:
                page.set_viewport_size({'width':width,'height':height})
                assert page.locator('[data-action="submit-order"]').evaluate('el=>{const r=el.getBoundingClientRect();return r.height>=58&&r.bottom<=innerHeight&&r.right<=innerWidth}')
            page.set_viewport_size({'width':1220,'height':800})
            page.locator('[data-action="cancel-payment"]').click()
            assert page.locator('.payment-card').count()==0
            assert page.locator('#amount').input_value()=='10'
            page.locator('[data-action="show-payment"]').click()
            page.evaluate('''() => {
              document.querySelectorAll('.payment-image').forEach((frame,index) => {
                const width=index ? 1708 : 828, height=index ? 2560 : 1124;
                const image=document.createElement('img');
                image.src='data:image/svg+xml,'+encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="white"/><rect y="${height-100}" width="100%" height="100" fill="blue"/></svg>`);
                frame.replaceChildren(image);
              });
            }''')
            page.wait_for_function("[...document.querySelectorAll('.payment-image img')].every(image=>image.complete&&image.naturalWidth)")
            assert page.evaluate('''() => [...document.querySelectorAll('.payment-card')].every(card => {
              const image=card.querySelector('img'), frame=card.querySelector('.payment-image');
              const imageBox=image.getBoundingClientRect(), frameBox=frame.getBoundingClientRect();
              const notice=document.querySelector('.recharge-screen .notice').getBoundingClientRect();
              return imageBox.bottom <= frameBox.bottom+1 && card.getBoundingClientRect().bottom <= notice.top+1
                && Math.abs(imageBox.width/imageBox.height-image.naturalWidth/image.naturalHeight)<.01;
            })''')
            page.screenshot(path=str(ROOT/'.tmp/recharge-packages-preview.png'))
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()

if __name__=='__main__':main()
