"""真实页面框选对象/字幕保护并提交；独立服务，不触碰用户生成队列。"""

import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright

from tests.test_clone_neutral_edit_browser import Handler


def test_preservation_region_selection_for_history_and_generation():
    server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    submissions, errors = [], []
    task = {'id':'historical','kind':'generate','status':'done',
        'request':{'input_mode':'materials','reference_mode':'prompt_video','source_id':'source','start':0,'end':4,
                   'reference_images':[],'prompt':'仅替换鸭子，字幕与其他内容不动。','resolution':'0.2MP 4:3 - 512x384','steps':20,'upscale':False},
        'result':{'video':'/outputs/historical.mp4'}}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge',headless=True)
            page = browser.new_page(viewport={'width':1440,'height':1000})
            page.on('pageerror',lambda error: errors.append(str(error)))

            def api(route):
                path = route.request.url.split('?')[0]
                if path.endswith('/config'):
                    route.fulfill(json={'resolutions':['0.2MP 4:3 - 512x384'],'settings':{'steps':20,'upscale':False},'models':{}})
                elif path.endswith('/tasks'):
                    route.fulfill(json={'items':[task],'paused':False})
                elif path.endswith(('/media','/clip')) or (path.endswith('/source') and '/tasks/' in path):
                    route.fulfill(path=str(ROOT/'prototypes/clone-center/assets/sample.mp4'),content_type='video/mp4')
                elif path.endswith('/assets/source'):
                    route.fulfill(json={'id':'source','kind':'video','name':'source.mp4','url':'/api/clone/assets/source/media'})
                elif path.endswith('/compile-prompt'):
                    body=route.request.post_data_json
                    route.fulfill(json={'prompt':body['prompt'],'manifest':[],'optimizer':{'source':'passthrough'}})
                elif path.endswith(('/tasks/preserve','/tasks/generate')):
                    submissions.append({'path':path,'body':route.request.post_data_json})
                    route.fulfill(json={'id':'new-task','kind':'generate','status':'queued'})
                else:
                    route.fulfill(json={})

            page.route('**/api/clone/**',api)
            page.goto(f'http://127.0.0.1:{server.server_port}/clone-center/index.html')
            expect(page.locator('#queueCount')).to_have_text('1')
            page.locator('.job-menu-trigger').click()
            page.get_by_role('menuitem',name='保留原片，仅替换对象',exact=True).click()
            page.wait_for_function("document.getElementById('preserveVideo').videoWidth>0")

            def draw(box):
                bounds=page.locator('#preserveSelection').bounding_box()
                x,y,w,h=bounds['x'],bounds['y'],bounds['width'],bounds['height']
                page.mouse.move(x+w*box[0],y+h*box[1]);page.mouse.down()
                page.mouse.move(x+w*box[2],y+h*box[3],steps=5);page.mouse.up()

            draw([.05,.15,.45,.75]);draw([.5,.15,.95,.75])
            page.locator('#preserveKind').select_option('protected')
            draw([.05,.8,.95,.97])
            expect(page.locator('.preserve-region-row')).to_have_count(3)
            out=ROOT/'outputs/clone-subject-preservation'
            out.mkdir(exist_ok=True)
            page.screenshot(path=str(out/'history-preservation-desktop.png'))
            page.set_viewport_size({'width':390,'height':844})
            page.locator('#preserveSubmit').scroll_into_view_if_needed()
            assert page.locator('#preserveDialog').evaluate('node=>node.scrollWidth<=node.clientWidth')
            expect(page.locator('#preserveSubmit')).to_be_visible()
            page.screenshot(path=str(out/'history-preservation-mobile.png'))
            page.locator('#preserveSubmit').click()
            expect(page.locator('#toast')).to_contain_text('区域保留任务已入队')
            assert submissions[0]['path'].endswith('/tasks/preserve')
            assert len(submissions[0]['body']['targets'])==2
            assert len(submissions[0]['body']['protected'])==1
            assert submissions[0]['body']['task_id']=='historical'
            page.set_viewport_size({'width':1440,'height':1000})
            page.locator('.job-menu-trigger').click()
            page.get_by_role('menuitem',name='重新生成',exact=True).click()
            expect(page.locator('#configurePreservation')).to_be_enabled()
            page.locator('#configurePreservation').click()
            page.wait_for_function("document.getElementById('preserveVideo').videoWidth>0")
            page.locator('#preserveKind').select_option('targets');draw([.05,.15,.45,.75])
            page.locator('#preserveKind').select_option('protected');draw([.05,.8,.95,.97])
            page.locator('#preserveSubmit').click()
            expect(page.locator('#preservationStatus')).to_contain_text('1 个对象、1 个保护区')
            expect(page.locator('#generate')).to_be_enabled()
            page.locator('#generate').click()
            expect(page.locator('#toast')).to_contain_text('已提交')
            assert submissions[1]['path'].endswith('/tasks/generate')
            body=submissions[1]['body']
            assert len(body['preservation_settings']['targets'])==1
            assert len(body['preservation_settings']['protected'])==1
            assert body['upscale'] is False
            page.locator('#outTime').fill('3');page.locator('#outTime').press('Tab')
            expect(page.locator('#generate')).to_be_disabled()
            expect(page.locator('#generateHint')).to_contain_text('区间已变化')
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown();server.server_close()
