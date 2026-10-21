"""端口发现、已打开功能页重连与三种生成提交；不调用 GPU。"""
import io
import json
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse

import pytest
from PIL import Image

from tests.test_cloud_h3_browser import BRIDGE, ROOT, Handler, sync_playwright

image_buffer=io.BytesIO()
Image.new('RGB',(32,32),'#76b799').save(image_buffer,format='PNG')
IMAGE=image_buffer.getvalue()

FIRST = 'http://127.0.0.1:47231'
SECOND = 'http://127.0.0.1:47232'


class EndpointHandler(Handler):
    def do_GET(self):
        if urlparse(self.path).path == '/demo-runtime.js':
            source=(ROOT/'desktop-workbench/src/demo-runtime.js').read_text(encoding='utf-8')
            data=(source+'\nwindow.__endpointTools={api,ensureLocalEndpoint};\n').encode()
            self.send_response(200)
            self.send_header('Content-Type','text/javascript; charset=utf-8')
            self.end_headers()
            self.wfile.write(data)
        elif self.path == '/':
            bridge = BRIDGE + '''<script>
            window.__apiBase=FIRST;
            const endpointInvoke=window.__TAURI__.core.invoke;
            window.__TAURI__.core.invoke=async(command,args)=>{
              if(command==='service_endpoint' || command==='service_status'){
                await new Promise(resolve=>setTimeout(resolve,150));
                return {running:true,web_url:window.__apiBase};
              }
              return endpointInvoke(command,args);
            };
            </script>'''.replace('FIRST', json.dumps(FIRST))
            document = (ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8')
            data = document.replace('<head>', '<head>'+bridge, 1).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def api_fixture(route, requests, submissions):
    request = route.request
    requests.append(request.url)
    path = urlparse(request.url).path
    if request.method == 'POST':
        submissions.append((request.url, request.post_data_buffer))
    if path == '/api/node-info':
        data = {'api':'minimax-compute-node','version':1}
    elif path == '/api/generate-upload':
        data = {'id':'endpoint-video','status':'queued'}
    elif path.endswith('/tasks/generate-prepared'):
        data = {'id':'endpoint-clone','status':'queued'}
    elif path.endswith('/image-studio/jobs'):
        data = {'id':'endpoint-image','status':'queued'} if request.method == 'POST' else {'jobs':[]}
    elif path.endswith('/image-studio/images'):
        data = {'images':[]}
    elif path.endswith('/clone/assets'):
        data = {'id':'endpoint-source'}
    elif path.endswith('/clone/config'):
        data = {'resolutions':['0.2MP 16:9 - 608x352'], 'settings':{'steps':8,'upscale':False},'models':{}}
    elif path.endswith('/config'):
        data = {'resolutions':['0.2MP 16:9 - 608x352'],'defaults':{'resolution':'0.2MP 16:9 - 608x352','duration':2,'steps':8},'acceleration_mode':'standard'}
    elif path == '/api/jobs':
        data = []
    else:
        data = {'ready':True,'h3_nodes':{'ok':True},'queue':{},'jobs':[],'items':[],'total':0}
    route.fulfill(json=data)


@pytest.mark.parametrize('initial_page', ['image', 'clone'])
def test_restored_function_page_waits_for_discovery(initial_page):
    server=ThreadingHTTPServer(('127.0.0.1',0),EndpointHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page()
            requests,submissions,errors=[],[],[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.add_init_script(f"localStorage.setItem('minimax-page',{json.dumps(initial_page)})")
            page.route('**/api/**',lambda route:api_fixture(route,requests,submissions))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            selector='.image-studio-frame' if initial_page=='image' else '.clone-center-frame'
            page.frame_locator(selector).locator('#prompt-editor' if initial_page=='image' else '#supplement-editor').wait_for()
            page.wait_for_function("document.querySelector('.settings-service-address').textContent.includes('47231')")
            page.wait_for_timeout(400)
            assert requests and all(url.startswith(FIRST+'/') for url in requests),requests
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()


def test_open_pages_and_generation_follow_restart_without_losing_drafts():
    server=ThreadingHTTPServer(('127.0.0.1',0),EndpointHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1000})
            requests,submissions,errors,dialogs=[],[],[],[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.on('dialog',lambda dialog:(dialogs.append(dialog.message),dialog.dismiss()))
            page.route('**/api/**',lambda route:api_fixture(route,requests,submissions))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function("document.querySelector('.settings-service-address').textContent.includes('47231')")
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('.reference-editor').fill('端口切换后的视频草稿')
            page.locator('.dock [data-target="image"]').click()
            image=page.frame_locator('.image-studio-frame')
            image.locator('#prompt-editor').fill('端口切换后的图片草稿')
            page.locator('.dock [data-target="clone"]').click()
            clone=page.frame_locator('.clone-center-frame')
            clone.locator('#supplement-editor').fill('端口切换后的克隆草稿')
            clone.locator('#videoFile').set_input_files(str(ROOT/'prototypes/clone-center/assets/sample.mp4'))
            image_src=page.locator('.image-studio-frame').get_attribute('src')
            clone_src=page.locator('.clone-center-frame').get_attribute('src')
            # 换端口后不发送刷新通知：提交前的发现也必须能及时重连。
            page.evaluate('window.__apiBase='+json.dumps(SECOND))
            with page.expect_response(SECOND+'/api/clone/tasks/generate-prepared'):
                clone.locator('#generate').click()
            page.locator('.dock [data-target="image"]').click()
            assert image.locator('#prompt').input_value()=='端口切换后的图片草稿'
            with page.expect_response(SECOND+'/api/image-studio/jobs') as response:
                image.locator('#generate').click()
            assert response.value.request.method=='POST'
            page.locator('.dock [data-target="workbench"]').click()
            assert page.locator('.work-prompt').input_value()=='端口切换后的视频草稿'
            with page.expect_response(SECOND+'/api/generate-upload'):
                page.locator('.generate').click()
            assert page.locator('.image-studio-frame').get_attribute('src')==image_src
            assert page.locator('.clone-center-frame').get_attribute('src')==clone_src
            generated=[url for url,_ in submissions if url.endswith(('/generate-upload','/tasks/generate-prepared','/image-studio/jobs'))]
            assert len(generated)==3 and all(url.startswith(SECOND+'/') for url in generated),generated
            assert not errors and not dialogs,(errors,dialogs)
            browser.close()
    finally:
        server.shutdown()


def test_reads_recover_after_port_change_but_mutations_are_never_replayed():
    server=ThreadingHTTPServer(('127.0.0.1',0),EndpointHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page()
            requests,submissions,attempts=[],[],[]
            def route_api(route):
                url=route.request.url
                if url.endswith(('/api/endpoint-read','/api/endpoint-mutation')):
                    attempts.append((route.request.method,url))
                    if url.startswith(FIRST) or route.request.method=='POST':
                        route.abort('connectionrefused')
                    else:route.fulfill(json={'ok':True})
                else:api_fixture(route,requests,submissions)
            page.route('**/api/**',route_api)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('window.__endpointTools')
            page.evaluate('window.__endpointTools.ensureLocalEndpoint(true)')
            page.evaluate('window.__apiBase='+json.dumps(SECOND))
            assert page.evaluate("window.__endpointTools.api('/api/endpoint-read')")=={'ok':True}
            assert attempts==[('GET',FIRST+'/api/endpoint-read'),('GET',SECOND+'/api/endpoint-read')]
            page.evaluate('window.__apiBase='+json.dumps(FIRST))
            assert page.evaluate("window.__endpointTools.api('/api/endpoint-mutation',{method:'POST'}).then(()=>false,()=>true)")
            assert attempts[-1]==('POST',SECOND+'/api/endpoint-mutation')
            assert sum(method=='POST' for method,_ in attempts)==1
            browser.close()
    finally:
        server.shutdown()


def test_all_open_pages_media_and_clone_upload_follow_new_port():
    server=ThreadingHTTPServer(('127.0.0.1',0),EndpointHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1000})
            requests,submissions,errors=[],[],[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.route('**/api/**',lambda route:api_fixture(route,requests,submissions))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('.reference-editor').fill('端口自动联动视频草稿')
            page.locator('.dock [data-target="image"]').click()
            image=page.frame_locator('.image-studio-frame')
            image.locator('#prompt-editor').fill('端口自动联动图片草稿')
            page.locator('.dock [data-target="clone"]').click()
            clone=page.frame_locator('.clone-center-frame')
            clone.locator('#supplement-editor').fill('端口自动联动克隆草稿')
            frames=[page.locator(selector).element_handle().content_frame()
                    for selector in ('.image-studio-frame','.clone-center-frame')]
            frame_sources=[page.locator(selector).get_attribute('src')
                           for selector in ('.image-studio-frame','.clone-center-frame')]
            for surface in [page,*frames]:
                surface.evaluate('''base=>{
                  const box=document.createElement('div');box.id='endpoint-media';box.hidden=true;
                  box.innerHTML=`<img data-src="${base}/api/lazy-thumbnail"><video poster="${base}/api/poster"></video><a href="${base}/api/download"></a>`;
                  (document.querySelector('#minimax-plan')||document.body).append(box);
                }''',FIRST)
            page.evaluate('window.__apiBase='+json.dumps(SECOND))
            page.evaluate("window.dispatchEvent(new Event('workbench-service-changed'))")
            for surface in [page,*frames]:
                surface.wait_for_function('''base=>{
                  const box=document.querySelector('#endpoint-media');
                  return box.querySelector('img').dataset.src===base+'/api/lazy-thumbnail'
                    &&box.querySelector('video').poster===base+'/api/poster'
                    &&box.querySelector('a').href===base+'/api/download';
                }''',arg=SECOND)
            # 再换一次端口，不广播，上传动作本身也必须重新发现地址。
            page.evaluate('window.__apiBase='+json.dumps(FIRST))
            with page.expect_response(FIRST+'/api/clone/assets'):
                clone.locator('#backgroundImageFile').set_input_files(
                    {'name':'background.png','mimeType':'image/png','buffer':IMAGE})
            page.locator('.dock [data-target="image"]').click()
            assert image.locator('#prompt').input_value()=='端口自动联动图片草稿'
            page.locator('.dock [data-target="workbench"]').click()
            assert page.locator('.work-prompt').input_value()=='端口自动联动视频草稿'
            assert clone.locator('#supplement').input_value()=='端口自动联动克隆草稿'
            assert frame_sources==[page.locator(selector).get_attribute('src')
                                   for selector in ('.image-studio-frame','.clone-center-frame')]
            assert all(not url.endswith('/generate-upload') for url,_ in submissions)
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()
