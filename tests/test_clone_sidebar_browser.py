"""真实页面验证三列布局、多图素材滚动及手机分区。"""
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
            data = (script + '\nwindow.__sidebar={state,renderMaterials,renderQueue,update};\n').encode()
            kind = 'text/javascript'
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)

def test_three_column_layout():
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
            page.add_init_script("localStorage.setItem('clone-center.queue-panel.expanded.v1','false')")
            for embedded in (False, True):
                for width, height in sizes:
                    page.set_viewport_size({'width':width,'height':height})
                    page.goto(f'http://127.0.0.1:{server.server_port}/' + ('parent' if embedded else 'clone-center/'))
                    frame = page.frames[1] if embedded else page.main_frame
                    frame.wait_for_function('window.__sidebar && document.querySelector("#generate").textContent==="开始生成"')
                    for count in (0,1,9):
                        frame.evaluate('''({count,url})=>{
                          const {state,renderMaterials,update}=window.__sidebar;
                          state.materials=Array.from({length:count},(_,i)=>({id:`image-${i}`,key:`key-${i}`,name:`reference-${i}.png`,url}));
                          renderMaterials();update();
                        }''', {'count':count,'url':IMAGE})
                        result = frame.evaluate('''()=>{
                          const rect=s=>{const r=document.querySelector(s).getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,width:r.width,height:r.height}};
                          return {left:rect('.guide'),preview:rect('.workspace'),queue:rect('#queuePanel'),
                            prompt:rect('#supplement'),button:rect('#generate'),
                            reference:rect('.guide-scroll'),editor:rect('.promptarea'),
                            pageOverflow:document.documentElement.scrollWidth>innerWidth,
                            folded:document.querySelector('#queuePanel').hidden,
                            toggle:!!document.querySelector('#queueToggle')};
                        }''')
                        case={'embedded':embedded,'width':width,'height':height,'images':count,**result}
                        evidence.append(case)
                        assert not result['pageOverflow'] and not result['folded'] and not result['toggle'], case
                        for name in ('prompt','button'):
                            box=result[name]
                            assert box['height']>=20 and box['y']>=0 and box['bottom']<=height+1, case
                            assert box['x']>=result['left']['x'] and box['right']<=result['left']['right'], case
                        assert result['reference']['bottom']<=result['editor']['y']+1, case
                        if width > 700:
                            expect(frame.locator('#queuePanel')).to_be_visible()
                            assert result['left']['right']<result['preview']['x']<result['preview']['right']<result['queue']['x'], case
                            assert abs(result['left']['bottom']-result['queue']['bottom'])<=1, case
                        if count==9:
                            frame.locator('#addMaterials').scroll_into_view_if_needed()
                            expect(frame.locator('#addMaterials')).to_be_in_viewport()
                            frame.locator('[data-material-reference="key-8"]').scroll_into_view_if_needed()
                            expect(frame.locator('[data-material-reference="key-8"]')).to_be_in_viewport()
                            expect(frame.locator('#generate')).to_be_in_viewport()
                        if count==1 and width in (390,1280,1920):
                            page.screenshot(path=str(OUT / f'three-column-{width}-{height}-{embedded}.png'))
                    if width<=700:
                        frame.locator('[data-clone-mobile-target="workspace"]').click()
                        expect(frame.locator('.workspace')).to_be_visible()
                        expect(frame.locator('.guide')).to_be_hidden()
                        frame.locator('#assetsToggle').click()
                        expect(frame.locator('#supplement')).to_be_visible()
                        frame.locator('[data-clone-mobile-target="queue"]').click()
                        expect(frame.locator('#queuePanel')).to_be_visible()
                        frame.locator('[data-clone-mobile-target="flow"]').click()
                        expect(frame.locator('#generate')).to_be_visible()
                    # 填满任务列表后仍只在右栏滚动，不占用预览区域。
                    if width>700:
                        frame.evaluate('''()=>{
                          const {state,renderQueue}=window.__sidebar;
                          state.jobs=Array.from({length:20},(_,i)=>({id:`job-${i}`,kind:'generate',status:'queued',request:{source_name:'参考视频.mp4'}}));
                          renderQueue();
                        }''')
                        assert frame.locator('#queue').evaluate('el=>el.scrollHeight>el.clientHeight')
                        expect(frame.locator('#queueCount')).to_have_text('20')
                        assert frame.locator('#queue').evaluate('el=>{el.scrollTop=el.scrollHeight;return el.scrollTop>0}')
            assert not errors, errors
            browser.close()
        (OUT / 'layout-validation.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'{len(evidence)} 组独立/嵌入页面尺寸和图片组合通过；三列、素材滚动与手机导航通过')
    finally:
        server.shutdown()


if __name__ == '__main__':
    test_three_column_layout()
