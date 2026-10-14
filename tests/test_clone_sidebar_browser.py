"""真实页面验证侧栏无滚动、无裁切以及多人物/弹窗操作。"""
import base64
import json
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright

OUT = ROOT / 'outputs/clone-sidebar-validation'
IMAGE = 'data:image/svg+xml;base64,' + base64.b64encode(
    b'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="180"><rect width="120" height="180" fill="#d8ded6"/><circle cx="60" cy="40" r="22" fill="#33443c"/><rect x="30" y="68" width="60" height="90" fill="#a64c41"/></svg>'
).decode()

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'web'), **kwargs)
    def log_message(self, *_args):
        pass
    def do_GET(self):
        if self.path.startswith('/parent'):
            data = b'<style>body{margin:0}iframe{width:100vw;height:100dvh;border:0}</style><iframe src="/clone-center/"></iframe>'
            kind = 'text/html'
        elif self.path.startswith('/clone-center/app.js'):
            script = (ROOT / 'web/clone-center/app.js').read_text(encoding='utf-8')
            data = (script + '\nwindow.__sidebar={state,renderPeople,update};\n').encode()
            kind = 'text/javascript'
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)

def test_sidebar_fits_without_scrolling():
    OUT.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sizes = [(320,320),(320,480),(360,640),(390,844),(700,600),(768,1024),
             (800,360),(1024,600),(1100,768),(1152,500),(1280,720),
             (1366,768),(1440,900),(1920,1080),(2560,1440)]
    evidence = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            def api(route):
                if '/config' in route.request.url:
                    route.fulfill(json={'resolutions':['0.2MP 16:9 - 608x352'], 'settings':{'depth_mode':'portrait','depth_model':'small','steps':20,'seed':'','upscale':True}, 'models':{}})
                else:
                    route.fulfill(json={'items':[], 'paused':False})
            page.route('**/api/clone/**', api)
            for embedded in (False, True):
                for width, height in sizes:
                    page.set_viewport_size({'width':width,'height':height})
                    page.goto(f'http://127.0.0.1:{server.server_port}/' + ('parent' if embedded else 'clone-center/'))
                    frame = page.frames[1] if embedded else page.main_frame
                    frame.wait_for_function('window.__sidebar && document.querySelector("#referenceMode").value==="prompt_video"')
                    if width <= 700:
                        frame.locator('[data-clone-mobile-target="workspace"]').click()
                    if width <= 1100:
                        frame.locator('#assetsToggle').click()
                    for people, count in [(0,0),(1,0),(1,1),(1,3),(1,9),(9,1)]:
                        frame.evaluate('''({people,count,url})=>{
                          const {state,renderPeople,update}=window.__sidebar;
                          Object.assign(state,{mode:people>1?'multi':people?'single':null,
                            people:Array.from({length:people},(_,i)=>({position:'中间',images:Array.from({length:count},(_,j)=>({id:`${i}-${j}`,name:'reference.png',url}))}))});
                          renderPeople();update();
                        }''', {'people':people,'count':count,'url':IMAGE})
                        result = frame.evaluate('''()=>{
                          const root=document.querySelector('.assetsarea'),content=document.querySelector('.assetscontent');
                          const rect=root.getBoundingClientRect();
                          const controls=[...root.querySelectorAll('button,select,textarea,.thumb')].filter(el=>el.getClientRects().length);
                          const clipped=controls.filter(el=>{const r=el.getBoundingClientRect();return r.width<1||r.height<1||r.top<rect.top-1||r.bottom>rect.bottom+1||r.left<rect.left-1||r.right>rect.right+1}).map(el=>el.id||el.className);
                          const boxes=[content,...root.querySelectorAll('#slots,.slot:not([hidden]),.slotimages:not(:empty)')];
                          return {scroll:boxes.filter(el=>el.scrollHeight>el.clientHeight+1||el.scrollWidth>el.clientWidth+1).map(el=>({id:el.id||el.className,scroll:el.scrollHeight,height:el.clientHeight})),clipped,
                            inViewport:rect.top>=0&&rect.bottom<=innerHeight+1,
                            pageOverflow:document.documentElement.scrollWidth>innerWidth,
                            heights:Object.fromEntries(['main','.layout','.workspace','.assetsarea','.assetscontent','#slots','.assettools','.supplement-field','.workspacefoot','.workspace > .panelhead'].map(s=>[s,document.querySelector(s).getBoundingClientRect().height])),
                            thumbs:[...root.querySelectorAll('.slot:not([hidden]) .thumb')].map(el=>el.getBoundingClientRect().height)};
                        }''')
                        case={'embedded':embedded,'width':width,'height':height,'people':people,'images':count,**result}
                        evidence.append(case)
                        assert not result['scroll'] and not result['clipped'] and result['inViewport'] and not result['pageOverflow'], case
                        assert all(h >= 18 for h in result['thumbs']), case
                        if people == 9:
                            frame.locator('#activePerson').select_option('8')
                            expect(frame.locator('.slot:not([hidden])')).to_have_attribute('data-image-slot','8')
                            assert frame.evaluate('window.__sidebar.state.people.length') == 9
                        if not embedded and people==1 and count==9 and width in (320,1280,1920):
                            page.screenshot(path=str(OUT / f'sidebar-{width}-{height}.png'))
                    frame.locator('#lightweightPromptOpen').click()
                    expect(frame.locator('#lightweightPromptDialog')).to_be_visible()
                    frame.locator('#lightweightPromptClose').click()
                    expect(frame.locator('#lightweightPromptDialog')).not_to_be_visible()
                    if width > 700:
                        frame.locator('#queueToggle').click()
                        queue_case = frame.evaluate('''()=>{
                          const panel=document.querySelector('.assetsarea'),content=document.querySelector('.assetscontent'),r=panel.getBoundingClientRect();
                          return {scroll:content.scrollHeight>content.clientHeight+1,top:r.top,bottom:r.bottom,height:innerHeight};
                        }''')
                        assert not queue_case['scroll'] and queue_case['top']>=0 and queue_case['bottom']<=queue_case['height']+1, (width,height,embedded,queue_case)
                        evidence.append({'embedded':embedded,'width':width,'height':height,'queueExpanded':True,**queue_case})
                        frame.locator('#queueToggle').click()
            # 专业场景独立弹窗仍保留背景图片、说明字段和生成校验。
            frame.locator('#referenceMode').select_option('extracted_depth')
            frame.evaluate("window.dispatchEvent(new MessageEvent('message',{source:window.parent,data:{type:'cloud-h3-state',engine:'compshare_h3',referenceType:'depth',jobs:[]}}))")
            frame.locator('#cloudSceneOpen').click()
            expect(frame.locator('#cloudSceneDialog')).to_be_visible()
            frame.locator('#sceneText').fill('雨夜街道')
            frame.locator('#cloudSceneClose').click()
            assert frame.locator('#sceneText').input_value() == '雨夜街道'
            assert not errors, errors
            browser.close()
        (OUT / 'layout-validation.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'{len(evidence)} 种侧栏尺寸/人物/图片组合无滚动、无裁切；选择人物和弹窗操作通过')
    finally:
        server.shutdown()

if __name__ == '__main__':
    test_sidebar_fits_without_scrolling()
