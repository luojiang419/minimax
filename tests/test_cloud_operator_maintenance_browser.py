"""真实 Edge 验证运营端自启设置、更新提示、校验失败重试与浏览器降级。"""
import json
from pathlib import Path
import sys
import threading
from http.server import ThreadingHTTPServer
from playwright.sync_api import sync_playwright
from tests.test_cloud_operator_layout import Handler,responses

ROOT=Path(__file__).resolve().parents[1]


def main():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    fixture=json.dumps(responses,ensure_ascii=False)
    script=r'''
window.__maintenance={autostart:false,autoCheck:true,currentVersion:'0.1.6',source:'https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/cloud-operator/latest.json',...JSON.parse(localStorage.getItem('maintenance-fixture')||'{}')};
window.__calls=[];window.__failDownload=false;window.__holdDownload=false;
const realInterval=window.setInterval.bind(window);window.setInterval=(callback,ms,...args)=>{if(ms===30*60*1000)window.__maintenanceTick=callback;return realInterval(callback,ms,...args)};
window.__TAURI__={core:{invoke:async(name,args={})=>{
 window.__calls.push({name,args});
 if(name==='operator_get_maintenance_settings')return {...window.__maintenance};
 if(name==='operator_set_autostart'||name==='operator_set_auto_check'){
  const key=name==='operator_set_autostart'?'autostart':'autoCheck';window.__maintenance[key]=args.enabled;localStorage.setItem('maintenance-fixture',JSON.stringify(window.__maintenance));return args.enabled;
 }
 if(name==='operator_check_update')return {currentVersion:'0.1.6',latestVersion:'0.1.7',available:true,downloaded:false,notes:'开机自启与更新修复\n<img src=x onerror=alert(1)>',message:'发现管理端新版本'};
 if(name==='operator_prepare_update'){
  if(window.__failDownload)throw new Error('安装包 SHA-256 校验失败，未安装');
  if(window.__holdDownload)await new Promise(resolve=>window.__releaseDownload=resolve);
  return {currentVersion:'0.1.6',latestVersion:args.expectedVersion,available:true,downloaded:true,notes:'保持原账号登录',message:'更新已下载并校验，可以安装'};
 }
 if(name==='operator_install_update')return null;
 if(name==='operator_get_close_behavior')return 'tray';
 if(name==='operator_load_session')return {refresh_token:'fixture-saved-refresh',base_url:'https://129.204.32.182:8443'};
 if(name==='operator_http')return {status:200,body:FIXTURE[args.path]||FIXTURE[args.path.split('?')[0]]||{}};
 return null;
}}};
'''.replace('FIXTURE',fixture)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            context=browser.new_context(viewport={'width':1220,'height':800})
            context.add_init_script(script)
            page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('#operatorUpdateBadge').get_by_text('新版本 0.1.7').wait_for()
            assert page.evaluate("window.__calls.filter(c=>c.name==='operator_check_update').length")==1
            page.locator('#dock [data-page=settings]').click()
            startup=page.get_by_role('checkbox',name='开机自启',exact=True)
            assert not startup.is_checked();startup.check();assert startup.is_checked();startup.uncheck()
            automatic=page.get_by_role('checkbox',name='自动检查更新',exact=True)
            automatic.uncheck();assert not automatic.is_checked()
            output=ROOT/'outputs/review/operator219';output.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=str(output/'settings.png'),full_page=True)
            page.reload();page.locator('#dock [data-page=settings]').wait_for()
            assert page.evaluate("window.__calls.filter(c=>c.name==='operator_check_update').length")==0
            page.locator('#dock [data-page=settings]').click()
            page.get_by_role('checkbox',name='自动检查更新',exact=True).check()
            page.locator('#operatorUpdateBadge').click()
            page.get_by_role('dialog',name='运营端软件更新').wait_for()
            assert page.locator('[data-maintenance-modal] img').count()==0
            page.evaluate('window.__failDownload=true')
            page.locator('[data-maintenance-action=download]').click()
            page.locator('[data-maintenance-modal]').get_by_text('安装包 SHA-256 校验失败，未安装',exact=False).wait_for()
            assert page.evaluate("window.__calls.filter(c=>c.name==='operator_install_update').length")==0
            page.evaluate('window.__failDownload=false;window.__holdDownload=true')
            page.locator('[data-maintenance-action=download]').click()
            page.wait_for_function('Boolean(window.__releaseDownload)')
            checks=page.evaluate("window.__calls.filter(c=>c.name==='operator_check_update').length")
            page.evaluate('window.__maintenanceTick()')
            assert page.evaluate("window.__calls.filter(c=>c.name==='operator_check_update').length")==checks
            page.evaluate('window.__releaseDownload()')
            page.locator('[data-maintenance-action=install]').wait_for()
            page.screenshot(path=str(output/'verified-update.png'),full_page=True)
            page.locator('[data-maintenance-action=install]').click()
            page.wait_for_function("window.__calls.some(c=>c.name==='operator_install_update')")
            install=page.evaluate("window.__calls.filter(c=>c.name==='operator_install_update').at(-1)")
            assert install['args']=={'expectedVersion':'0.1.7'},install
            assert not errors,errors
            context.close()
            web=browser.new_context()
            web.route('https://129.204.32.182:8443/**',lambda route:route.abort())
            web_page=web.new_page();web_page.goto(f'http://127.0.0.1:{server.server_port}/')
            web_page.get_by_role('heading',name='运营与客服登录').wait_for()
            assert web_page.locator('#operatorUpdateBadge').is_hidden()
            web.close();browser.close()
        print('PASS: Edge autostart/auto-check preferences, startup notification, manual update, escaped notes, failed checksum retry, pinned installation, download/check exclusion and browser-only mode')
    finally:server.shutdown();server.server_close()


if __name__=='__main__':main()
