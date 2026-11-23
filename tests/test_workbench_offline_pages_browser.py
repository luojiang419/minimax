"""隔离服务及 GPU 的功能页离线访问、生成检查和服务恢复验收。"""
import threading
from http.server import ThreadingHTTPServer

from tests.test_cloud_h3_browser import BRIDGE, ROOT, Handler, sync_playwright


class OfflineHandler(Handler):
    def do_GET(self):
        if self.path == '/':
            bridge = BRIDGE + """<script>
              const originalInvoke=window.__TAURI__.core.invoke;
              window.__TAURI__.core.invoke=async(command,args={})=>{
                if(command==='service_status')return {running:window.__serviceRunning,web_url:window.__apiBase||location.origin};
                if(command==='start_service'){window.__commands.push(command);window.__serviceRunning=true;return {status:{running:true,web_url:window.__apiBase||location.origin}};}
                if(command==='list_local_works')return {items:[{id:'offline',filename:'offline.mp4',localPath:'C:/test/offline.mp4',offline:true}],total:1};
                return originalInvoke(command,args);
              };
            </script>"""
            data = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8').replace('<head>', '<head>' + bridge, 1).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def test_offline_pages_and_generation_checks():
    server = ThreadingHTTPServer(('127.0.0.1', 0), OfflineHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    evidence = ROOT / 'outputs/offline-pages-validation'
    evidence.mkdir(parents=True, exist_ok=True)
    running = False
    submissions = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1440, 'height':900})
            errors, dialogs = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))

            def api(route):
                path = route.request.url.split('?')[0]
                if path.endswith('/clone/assets'):
                    route.fulfill(json={'id':'fixture-video'})
                    return
                if not running:
                    route.abort('connectionrefused')
                    return
                if route.request.method == 'POST':
                    if path.endswith('/generate-upload'):
                        submissions.append((path, None))
                        route.fulfill(json={'id':'video-ok','status':'queued','prompt':'保留的视频草稿'})
                        return
                    submissions.append((path, route.request.post_data_json))
                if path.endswith('/compile-prompt'):
                    route.fulfill(json={'prompt':route.request.post_data_json['prompt'], 'optimizer':{'source':'template'}, 'manifest':[]})
                elif path.endswith('/tasks/generate-prepared'):
                    route.fulfill(json={'id':'clone-ok', 'status':'queued'})
                elif path.endswith('/image-studio/jobs'):
                    route.fulfill(json={'id':'image-ok'} if route.request.method == 'POST' else {'jobs':[]})
                elif path.endswith('/image-studio/images'):
                    route.fulfill(json={'images':[{'id':'fixture','url':'/api/image-studio/images/fixture/file','prompt':'fixture'}]})
                elif path.endswith('/image-studio/images/fixture/file'):
                    route.fulfill(path=str(ROOT / 'prototypes/clone-center/assets/reference-example.jpg'),content_type='image/jpeg')
                elif path.endswith('/config'):
                    route.fulfill(json={'resolutions':['0.2MP 16:9 - 608x352'], 'acceleration_mode':'standard', 'defaults':{'resolution':'0.2MP 16:9 - 608x352', 'steps':12,'duration':4}})
                elif path.endswith('/tasks'):
                    route.fulfill(json={'items':[], 'paused':False})
                elif path.endswith('/api/jobs'):
                    route.fulfill(json=[])
                else:
                    route.fulfill(json={'ready':True, 'queue':{}, 'jobs':[], 'items':[], 'total':0})

            page.route('**/api/**', api)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            for target in ('image', 'workbench', 'clone', 'works'):
                page.locator(f'.dock [data-target="{target}"]').click()
                assert page.locator(f'[data-page="{target}"]').is_visible()
            page.wait_for_function("document.querySelector('.works-grid').textContent.includes('offline.mp4')")
            assert not dialogs, dialogs
            assert not page.evaluate("window.__commands.filter(x=>['start_service','start_aux_service','restart_service'].includes(x))")
            page.locator('.dock [data-target="image"]').click()
            image = page.frame_locator('.image-studio-frame')
            image.locator('#prompt-editor').fill('保留的图片草稿')
            assert not errors, errors
            assert image.locator('#form').evaluate('el=>el.checkValidity()'), image.locator('#form').evaluate('el=>[...el.elements].filter(x=>x.validity&&!x.validity.valid).map(x=>[x.id,x.value,x.validationMessage])')
            with page.expect_event('dialog'):
                image.locator('#generate').click()
            assert len(dialogs) == 1 and '后端服务未启动' in dialogs[-1]
            assert image.locator('#prompt').input_value() == '保留的图片草稿'
            page.screenshot(path=str(evidence / 'image-offline.png'))
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('.reference-editor').fill('保留的视频草稿')
            with page.expect_event('dialog'):
                page.locator('.generate').click()
            assert len(dialogs) == 2 and '后端服务未启动' in dialogs[-1]
            page.locator('.dock [data-target="clone"]').click()
            clone = page.frame_locator('.clone-center-frame')
            clone.locator('#supplement-editor').fill('保留的克隆草稿')
            clone.locator('#videoFile').set_input_files(str(ROOT / 'prototypes/clone-center/assets/sample.mp4'))
            with page.expect_event('dialog'):
                clone.locator('#generate').click()
            assert len(dialogs) == 3 and '后端服务未启动' in dialogs[-1]
            assert not submissions
            assert clone.locator('#supplement').input_value() == '保留的克隆草稿'
            assert clone.locator('#steps').get_attribute('min') == '4'
            page.screenshot(path=str(evidence / 'clone-offline.png'))
            # 手动启动服务，模拟 Rust 发出的连接同步事件；不重载 iframe。
            running = True
            page.evaluate("window.__apiBase='http://127.0.0.1:17860'")
            page.locator('.dock [data-target="overview"]').click()
            page.locator('.start-service').click()
            page.evaluate("window.dispatchEvent(new Event('workbench-service-changed'))")
            page.locator('.dock [data-target="clone"]').click()
            assert clone.locator('#supplement').input_value() == '保留的克隆草稿'
            clone.locator('#steps').evaluate("el=>el.value='8'")
            with page.expect_response('**/api/clone/tasks/generate-prepared'):
                clone.locator('#generate').click()
            assert any(path.endswith('/tasks/generate-prepared') and body['steps'] == 8 for path, body in submissions)
            page.locator('.dock [data-target="image"]').click()
            assert image.locator('#prompt').input_value() == '保留的图片草稿'
            image.locator('#generate').click()
            image.locator('#notice').filter(has_text='图片任务已加入').wait_for()
            assert any(path.endswith('/image-studio/jobs') and body['prompt'] == '保留的图片草稿' for path, body in submissions)
            image.locator('[data-image-id="fixture"]').click()
            assert image.locator('#preview').get_attribute('src') == 'http://127.0.0.1:17860/api/image-studio/images/fixture/file'
            page.locator('.dock [data-target="workbench"]').click()
            assert page.locator('.work-prompt').input_value() == '保留的视频草稿'
            with page.expect_response('**/api/generate-upload'):
                page.locator('.generate').click()
            assert len(dialogs) == 3, dialogs
            # 云端视频无需本地服务。
            running = False
            page.evaluate('window.__serviceRunning=false')
            page.locator('.dock [data-target="settings"]').click()
            page.locator('[data-setting="generation"]').click()
            page.locator('.performance-engine').select_option('compshare_h3')
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('.generate').click()
            page.wait_for_function('window.__submitted!==null')
            assert len(dialogs) == 3 and not errors, (dialogs, errors)
            browser.close()
    finally:
        server.shutdown()
