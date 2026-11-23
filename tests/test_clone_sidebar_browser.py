"""真实页面验证三列紧凑素材、完整提示词编辑框及手机分区。"""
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
    sizes = [(320,480),(360,640),(390,844),(700,600),(768,1024),
             (800,520),(1024,600),(1100,768),(1152,500),(1280,720),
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
            page.route('**/layout-video.mp4', lambda route: route.fulfill(path=str(ROOT / 'prototypes/clone-center/assets/sample.mp4'), content_type='video/mp4'))
            page.add_init_script("localStorage.setItem('clone-center.queue-panel.expanded.v1','false')")
            for embedded in (False, True):
                for width, height in sizes:
                    page.set_viewport_size({'width':width,'height':height})
                    page.goto(f'http://127.0.0.1:{server.server_port}/' + ('parent' if embedded else 'clone-center/'))
                    frame = page.frames[1] if embedded else page.main_frame
                    frame.wait_for_function('window.__sidebar && document.querySelector("#generate").textContent==="开始生成"')
                    for count in (0,1,4,9):
                        frame.evaluate('''({count,url})=>{
                          const {state,renderMaterials,update}=window.__sidebar;
                          Object.assign(state,{url:count?'/layout-video.mp4':'',sourceId:count?'source-test':null,name:count?'sample.mp4':'',duration:count?15:0,start:0,end:count?2:0});
                          const preview=document.querySelector('#uploadPreview');
                          preview.hidden=!count;
                          if(count) preview.src='/layout-video.mp4';
                          document.querySelector('#uploadPlaceholder').hidden=!!count;
                          document.querySelector('#uploadVideo').classList.toggle('has-video',!!count);
                          state.materials=Array.from({length:count},(_,i)=>({id:`image-${i}`,key:`key-${i}`,name:`reference-${i}.png`,url}));
                          renderMaterials();update();
                        }''', {'count':count,'url':IMAGE})
                        frame.locator('.guide-scroll').evaluate('el=>el.scrollTop=0')
                        result = frame.evaluate('''()=>{
                          const rect=s=>{const r=document.querySelector(s).getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,width:r.width,height:r.height}};
                          const bounds=rect('.guide');
                          const clipped=[...document.querySelectorAll('.guide #uploadVideo,.guide #filename,.guide #addMaterials,.guide #sourceReference button,.guide #materialSlots .material-card,.guide #materialSlots img,.guide #materialSlots button,.guide #supplement,.guide #generate,.guide #lightweightPromptOpen')].filter(el=>el.getClientRects().length).filter(el=>{
                            const r=el.getBoundingClientRect(), inGrid=el.closest(".material-grid"), parent=el.closest('.material-card')||el.closest('.guide-scroll,.promptarea'), p=parent.getBoundingClientRect();
                            const scrollable=parent.classList.contains('guide-scroll')&&parent.scrollHeight>parent.clientHeight+1;
                            return r.width<1||r.height<12||r.left<bounds.x-1||r.right>bounds.right+1||(!inGrid&&!scrollable&&(r.top<bounds.y-1||r.bottom>bounds.bottom+1))||r.left<p.left-1||r.right>p.right+1||(!scrollable&&(!inGrid||el.closest(".material-card"))&&(r.top<p.top-1||r.bottom>p.bottom+1));
                          }).map(el=>({id:el.id||el.className||el.tagName,rect:el.getBoundingClientRect().toJSON()}));
                          const scroll=[...document.querySelectorAll('.guide,.guide-scroll,.reference-assets,.assetscontent,#materialSlots,.promptarea,#materialEditor')].filter(el=>el.scrollHeight>el.clientHeight+1||el.scrollWidth>el.clientWidth+1).map(el=>({id:el.id||el.className,h:el.clientHeight,sh:el.scrollHeight,w:el.clientWidth,sw:el.scrollWidth}));
                          return {clipped,scroll,left:rect('.guide'),preview:rect('.workspace'),queue:rect('#queuePanel'),
                            prompt:rect('#supplement'),button:rect('#generate'),
                            reference:rect('.guide-scroll'),editor:rect('.promptarea'),
                            pageOverflow:document.documentElement.scrollWidth>innerWidth,
                            folded:document.querySelector('#queuePanel').hidden,
                            toggle:!!document.querySelector('#queueToggle')};
                        }''')
                        case={'embedded':embedded,'width':width,'height':height,'images':count,**result}
                        evidence.append(case)
                        if result['clipped']:
                            page.screenshot(path=str(OUT / 'failure.png'))
                            print(json.dumps(case,ensure_ascii=False))
                        assert not result['pageOverflow'] and not result['folded'] and result['toggle'], case
                        assert not result['clipped'], case
                        assert all(item['id']=='guide-scroll' and height<=650 for item in result['scroll']), case
                        assert frame.locator('#length').count()==0
                        assert frame.locator('#rangeHint').count()==0
                        assert frame.locator('#materialSlots .material-card').count()==count
                        assert frame.locator('#materialSlots .material-card').evaluate_all("""cards=>cards.every(card=>{
                          const image=card.querySelector('img').getBoundingClientRect();
                          const label=card.querySelector('.material-reference').getBoundingClientRect();
                          const buttons=[...card.querySelectorAll('.material-actions button')].map(button=>button.getBoundingClientRect());
                          const bounds=card.getBoundingClientRect();
                          return image.height>=16 && Math.abs(bounds.width-bounds.height)<=1 && label.top>=image.bottom-1 && buttons.every((r,index)=>r.height>=24 && r.width>=16 && r.top>=label.bottom-1 && (!index||r.left>=buttons[index-1].right));
                        })"""), case
                        if count==1:
                            card = frame.locator('#materialSlots .material-card').first.bounding_box()
                            grid_width = frame.locator('.material-grid').bounding_box()['width']
                            assert abs(card['width'] - (grid_width-14)/3)<=1, case
                        grid=frame.locator('.material-grid')
                        if count==1 and height>=700:
                            if not grid.evaluate('el=>el.scrollHeight<=el.clientHeight+1'):
                                page.screenshot(path=str(OUT / 'failure.png'))
                                print(json.dumps({**case,'grid':grid.evaluate('el=>({h:el.clientHeight,sh:el.scrollHeight,w:el.clientWidth})')},ensure_ascii=False))
                            assert grid.evaluate('el=>el.scrollHeight<=el.clientHeight+1'), case
                        if grid.evaluate('el=>el.scrollHeight>el.clientHeight+1'):
                            assert grid.evaluate('el=>{el.scrollTop=el.scrollHeight;return el.scrollTop>0}'), case
                            if count:
                                frame.locator('#materialSlots .material-card').last.locator('[data-material-remove]').scroll_into_view_if_needed()
                            grid.evaluate('el=>el.scrollTop=0')
                        if height>650:
                            assert frame.locator('.guide-scroll').evaluate('el=>{el.scrollTop=100;return el.scrollTop}')==0
                        for name in ('prompt','button'):
                            box=result[name]
                            assert box['height']>=20 and box['y']>=0 and box['bottom']<=height+1, case
                            assert box['x']>=result['left']['x'] and box['right']<=result['left']['right'], case
                        assert result['prompt']['height']>=118, case
                        assert result['reference']['bottom']<=result['editor']['y']+1, case
                        if width > 700:
                            expect(frame.locator('#queuePanel')).to_be_visible()
                            assert result['left']['right']<result['preview']['x']<result['preview']['right']<result['queue']['x'], case
                            assert abs(result['left']['bottom']-result['queue']['bottom'])<=1, case
                        frame.locator('#supplement-editor').fill('保留 <Video 1> 的动作，使用参考图片中的外观。')
                        frame.locator('#materialOptimizerState').evaluate("el=>el.textContent='已使用默认克隆模板，可继续编辑本次需求。'")
                        assert frame.locator('#supplement').bounding_box()['height']>=118, case
                        generate=frame.locator('#generate').bounding_box()
                        assert generate['y']+generate['height']<=height+1, case
                        if count in (1,9) and width in (390,1280,1440,1920):
                            page.screenshot(path=str(OUT / f'full-sidebar-{width}-{height}-{embedded}-{count}.png'))
                        frame.locator('#supplement-editor').fill('')
                        frame.locator('#materialOptimizerState').evaluate("el=>el.textContent=''")
                    if width<=700:
                        frame.locator('[data-clone-mobile-target="workspace"]').click()
                        expect(frame.locator('.workspace')).to_be_visible()
                        expect(frame.locator('.guide')).to_be_hidden()
                        frame.locator('#assetsToggle').click()
                        expect(frame.locator('#supplement-editor')).to_be_visible()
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
        print(f'{len(evidence)} 组独立/嵌入页面尺寸和图片组合通过；三列、图片操作无挤压、图片内部滚动与手机导航通过')
    finally:
        server.shutdown()


if __name__ == '__main__':
    test_three_column_layout()
