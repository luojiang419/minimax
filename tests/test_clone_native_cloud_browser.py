"""Windows 云端克隆不提供任何本地 API，验证真实 File 缓存与完整提交链路。"""
import base64
import json
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from PIL import Image  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from app.clone_depth_runtime import find_tool  # noqa: E402
from tests.test_cloud_h3_browser import BRIDGE  # noqa: E402


class Handler(SimpleHTTPRequestHandler):
    clip = b''
    engine = 'compshare_h3'

    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(ROOT/'desktop-workbench/src'),**kwargs)

    def log_message(self,*_args):
        pass

    def do_GET(self):
        if self.path == '/':
            bridge = BRIDGE.replace("window.__engine = 'local'", f"window.__engine = '{self.engine}'")
            bridge += '''<script>const original=__TAURI__.core.invoke;window.clips=[];
              __TAURI__.core.invoke=async(name,args)=>{
                if(name==='cloud_clone_capabilities')return {native_materials:true};
                if(name==='cloud_h3_clip_video') {clips.push(args);return (await fetch('/test-clip')).json();}
                if(name==='platform_service_config') return {base_url:'https://cloud.test'};
                if(name==='platform_http') {
                  if(args.path==='/jobs'&&args.method==='POST') {window.__submitted=JSON.parse(args.body).payload;return {status:200,body:{id:'cloud-123'}};}
                  if(args.path==='/wallet') return {status:200,body:{available:850,reserved:0}};
                  return {status:200,body:{id:'fixture-user',username:'fixture',items:[],prices:[]}};
                }
                return original(name,args);
              };</script>'''
            data=(ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8').replace('<head>','<head>'+bridge,1).encode()
            kind='text/html'
        elif self.path.startswith('/clone-center/app.js'):
            data=((ROOT/'desktop-workbench/src/clone-center/app.js').read_text(encoding='utf-8')+
                '\nwindow.__clone={state,restoreGeneration,openVideoCompare,get native(){return nativeMaterials}};\n').encode()
            kind='text/javascript'
        elif self.path == '/test-clip':
            data=json.dumps({'data_url':'data:video/mp4;base64,'+base64.b64encode(self.clip).decode(),'size':len(self.clip)}).encode()
            kind='application/json'
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)


@pytest.mark.parametrize('engine',['compshare_h3','platform_h3'])
def test_desktop_cloud_clone_without_python_api(engine):
    with tempfile.TemporaryDirectory() as temp:
        image=Path(temp)/'reference.jpg'
        Image.new('RGB',(128,128),'red').save(image)
        clip=Path(temp)/'clip.mp4'
        subprocess.run([find_tool(ROOT,'ffmpeg'),'-v','error','-y','-ss','1','-i',
            str(ROOT/'prototypes/clone-center/assets/sample.mp4'),'-t','2','-c:v','libx264','-an',str(clip)],check=True)
        Handler.clip=clip.read_bytes()
        Handler.engine=engine
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='msedge',headless=True)
                page=browser.new_page(viewport={'width':1440,'height':900})
                page.add_init_script("sessionStorage.setItem('minimax-platform-access','fixture-access');sessionStorage.setItem('minimax-platform-user-id','fixture-user');")
                errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                calls=[]
                def unavailable(route):
                    calls.append(route.request.url)
                    route.abort('connectionrefused')
                page.route('http://127.0.0.1:7860/**',unavailable)
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.locator('.dock [data-target="clone"]').click()
                frame=page.frame_locator('.clone-center-frame')
                expect(frame.locator('#addMaterials')).to_be_visible()
                # 初次配置探测可以失败，素材与生成不能再访问 Python API。
                page.wait_for_function("document.querySelector('.clone-center-frame').contentWindow.__clone?.native")
                calls.clear()
                frame.locator('#videoFile').set_input_files(str(ROOT/'prototypes/clone-center/assets/sample.mp4'))
                expect(frame.locator('#sourceReference')).to_contain_text('V1')
                frame.locator('#materialFiles').set_input_files([str(image),str(image)])
                expect(frame.locator('#assetCount')).to_have_text('2 / 9 张')
                frame.locator('#supplement-editor').fill('将 <Video 1> 中的主体改为 <Picture 2> 的颜色，保留 <Picture 1> 的风格')
                frame.locator('#inTime').fill('1')
                frame.locator('#inTime').press('Tab')
                frame.locator('#outTime').fill('3')
                frame.locator('#outTime').press('Tab')
                expect(frame.locator('#generate')).to_be_enabled()
                frame.get_by_role('button',name='前移 P2',exact=True).click()
                frame.locator('#generate').click()
                page.wait_for_function('window.__submitted!==null')
                payload=page.evaluate('window.__submitted')
                assert [row['type'] for row in payload['content']]==['text','image_url','image_url','video_url']
                assert 'retention_analysis' in payload['content'][0]['text']
                assert '<Picture 3>' not in payload['content'][0]['text']
                assert page.evaluate('clips.map(({start,end})=>[start,end])')==[[1,3]]
                assert not any('/api/clone/assets' in url or '/compile-prompt' in url for url in calls),calls
                assert page.evaluate('window.__serviceRunning') is False
                request=frame.locator('body').evaluate('()=>window.__clone.state.materials.map(item=>item.id)')
                assert all(value.startswith('desktop-cloud-') for value in request)
                # 刷新 iframe 后从 IndexedDB 回填原任务，图片和视频仍存在。
                job=page.evaluate("JSON.parse(localStorage.getItem('minimax-cloud-h3-tasks'))[0]")
                page.locator('.clone-center-frame').evaluate('el=>el.contentWindow.location.reload()')
                page.wait_for_function("document.querySelector('.clone-center-frame').contentWindow.__clone?.native")
                frame.locator('body').evaluate('(el,job)=>window.__clone.restoreGeneration({request:job.cloneRequest,id:job.id,cloud:true})',job)
                expect(frame.locator('#assetCount')).to_have_text('2 / 9 张')
                expect(frame.locator('#uploadPreview')).to_have_js_property('readyState',4)
                frame.locator('body').evaluate('''async(el,job)=>{
                    const result=await (await fetch('/test-clip')).json();
                    await window.__clone.openVideoCompare({id:job.id,request:job.cloneRequest,cloud:true,result:{video:result.data_url}});
                }''',job)
                expect(frame.locator('#videoCompareSource')).to_have_js_property('readyState',4)
                assert frame.locator('#videoCompareSource').get_attribute('src').startswith('blob:')
                frame.locator('#videoCompareDialog').evaluate('dialog=>dialog.close()')
                assert not errors,errors
                out=ROOT/'outputs/clone-native-cloud-validation'
                out.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(out/f'{engine}-without-python.png'))
                (out/f'{engine}-report.json').write_text(json.dumps({'backend_running':False,'payload_types':[row['type'] for row in payload['content']],
                    'clip_intervals':page.evaluate('clips.map(({start,end})=>[start,end])'),'errors':errors,'backend_requests':calls},indent=2),encoding='utf-8')
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
