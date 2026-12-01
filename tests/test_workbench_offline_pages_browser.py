"""隔离服务及 GPU 的功能页离线访问、生成检查和服务恢复验收。"""
import json
import threading
from http.server import ThreadingHTTPServer

from tests.test_cloud_h3_browser import BRIDGE, ROOT, Handler, sync_playwright
from tests.test_image_studio_viewer_browser import expect
from tests.test_workflow_picker_browser import catalog


class OfflineHandler(Handler):
    def do_GET(self):
        if self.path == '/':
            bridge = BRIDGE + """<script>
              const originalInvoke=window.__TAURI__.core.invoke;
              window.__TAURI__.core.invoke=async(command,args={})=>{
                if(['service_status','service_endpoint'].includes(command))return {running:window.__serviceRunning,web_url:window.__apiBase||location.origin};
                if(command==='start_service'){window.__commands.push(command);await window.fixtureStart();window.__serviceRunning=true;return {status:{running:true,web_url:window.__apiBase||location.origin}};}
                if(command==='workflow_center'&&args.request?.action==='offline_choices')return window.__localChoices;
                if(command==='get_assistant_settings')return {enabled:false};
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
    images = catalog('图片') + [{'id':'custom-krea','type':'图片','family':'Krea2','name':'本机 Krea 预设','steps':17,'supported':True}]
    videos = [row for row in catalog('视频') if not row.get('nsfw')]
    choices = {'defaults':{'图片':'','视频':''},'workflows':images+videos}
    offline_choices = {**choices,'workflows':[{**row,'ready':None} for row in choices['workflows']]}

    def start_service():
        nonlocal running
        running = True

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1440, 'height':900})
            errors, dialogs = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
            page.expose_function('fixtureStart', start_service)
            page.add_init_script('window.__localChoices = '+json.dumps(offline_choices))

            def api(route):
                path = route.request.url.split('?')[0]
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
                elif path.endswith('/workflows'):
                    route.fulfill(json=choices)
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
            for target in ('image', 'workbench', 'works'):
                page.locator(f'.dock [data-target="{target}"]').click()
                assert page.locator(f'[data-page="{target}"]').is_visible()
            page.wait_for_function("document.querySelector('.works-grid').textContent.includes('offline.mp4')")
            assert not dialogs, dialogs
            assert not page.evaluate("window.__commands.filter(x=>['start_service','start_aux_service','restart_service'].includes(x))")
            page.locator('.dock [data-target="image"]').click()
            image = page.frame_locator('.image-studio-frame')
            expect(image.locator('#imageWorkflow option[value="custom-krea"]')).to_have_count(1)
            image.get_by_role('button',name='图片生成工作流',exact=True).click()
            menu = image.get_by_role('dialog',name='选择图片生成工作流',exact=True)
            expect(menu.get_by_role('group')).to_have_count(5)
            assert menu.get_by_role('group').evaluate_all('groups=>groups.map(group=>group.getAttribute("aria-label"))') == ['Qwen 2.1','H3 Image','Krea2','MOSS','可选工作流']
            optional = menu.get_by_role('button',name='可选工作流',exact=True)
            expect(optional).to_have_attribute('aria-expanded','false')
            optional.click()
            expect(menu.locator('[data-workflow-value="zit-i2i"]')).to_be_visible()
            assert set(menu.locator('[data-workflow-value]').evaluate_all('rows=>rows.map(row=>row.dataset.workflowValue)')) == {'',*(row['id'] for row in images)}
            menu.locator('[data-workflow-value="custom-krea"] .workflow-picker-choice').click()
            expect(image.locator('#steps')).to_have_value('17')
            image.locator('#generate').click()
            dialog = image.get_by_role('dialog',name='生成服务未启动')
            dialog.get_by_role('button',name='取消',exact=True).click()
            expect(dialog).to_have_count(0)
            assert not submissions and not running
            image.locator('#prompt-editor').fill('保留的图片草稿')
            assert not errors, errors
            assert image.locator('#form').evaluate('el=>el.checkValidity()'), image.locator('#form').evaluate('el=>[...el.elements].filter(x=>x.validity&&!x.validity.valid).map(x=>[x.id,x.value,x.validationMessage])')
            page.locator('.dock [data-target="workbench"]').click()
            page.get_by_role('button',name='视频生成工作流',exact=True).click()
            expect(page.locator('.workflow-picker-menu:visible [data-workflow-value="h3-ref-turbo4-flow"]')).to_be_visible()
            page.keyboard.press('Escape')
            page.locator('#creation-prompt-editor').fill('保留的视频草稿')
            page.locator('.generate').click()
            page.get_by_role('dialog',name='生成服务未启动').get_by_role('button',name='取消',exact=True).click()
            assert not submissions
            page.locator('.dock [data-target="image"]').click()
            image.locator('#generate').click()
            expect(dialog).to_be_visible()
            page.screenshot(path=str(evidence / 'image-offline.png'))
            page.evaluate("window.__apiBase='http://127.0.0.1:17860'")
            dialog.get_by_role('button',name='启动生成服务',exact=True).click()
            expect(dialog).to_have_count(0)
            assert running and not submissions
            assert page.evaluate("window.__commands.filter(x=>x==='start_service').length") == 1
            assert image.locator('#prompt').input_value() == '保留的图片草稿'
            expect(image.locator('#imageWorkflow')).to_have_value('custom-krea')
            with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/image-studio/jobs')):
                image.locator('#generate').click()
            assert any(path.endswith('/image-studio/jobs') and body['prompt'] == '保留的图片草稿' and body['workflow_id']=='custom-krea' for path, body in submissions)
            image.locator('[data-image-id="fixture"]').click()
            assert image.locator('#preview').get_attribute('src') == 'http://127.0.0.1:17860/api/image-studio/images/fixture/file'
            page.locator('.dock [data-target="workbench"]').click()
            assert page.locator('.work-prompt').input_value() == '保留的视频草稿'
            with page.expect_response('**/api/generate-upload'):
                page.locator('.generate').click()
            assert not dialogs, dialogs
            # 云端视频无需本地服务。
            running = False
            page.evaluate('window.__serviceRunning=false')
            page.locator('.dock [data-target="settings"]').click()
            page.locator('[data-setting="generation"]').click()
            page.locator('.performance-engine').select_option('compshare_h3')
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('.generate').click()
            page.wait_for_function('window.__submitted!==null')
            assert not dialogs and not errors, (dialogs, errors)
            browser.close()
    finally:
        server.shutdown()
