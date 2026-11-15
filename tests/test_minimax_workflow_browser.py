"""图片预设入口和缺失参考图的可见提示。"""
import io,threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse
from PIL import Image
from playwright.sync_api import sync_playwright,expect
from tests.test_cloud_h3_browser import Handler
from tests.test_dynamic_endpoints_browser import api_fixture

def test_minimax_preset_and_missing_reference_message():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    workflow={'id':'minimax-image-default','family':'MiniMaxImage','name':'MiniMax Image','type':'图片','ready':True,'supported':True,'steps':6,'max_references':16}
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page()
            def response(route):
                path=urlparse(route.request.url).path
                if path.endswith('/image-studio/workflows'):return route.fulfill(json={'defaults':{'图片':''},'workflows':[workflow]})
                if path.endswith('/minimax-image/prepare'):return route.fulfill(json={'state':'ready','progress':100,'message':'MiniMax Image资源已就绪'})
                if path.endswith('/image-studio/status'):return route.fulfill(json={'ready':True})
                return api_fixture(route,[],[])
            page.route('**/api/**',response)
            page.goto(f'http://127.0.0.1:{server.server_port}/image-studio/index.html')
            page.locator('#imageWorkflow option[value="minimax-image-default"]').wait_for(state='attached')
            page.select_option('#imageWorkflow','minimax-image-default',force=True)
            expect(page.locator('#imageModel')).to_have_value('minimax-image');expect(page.locator('#steps')).to_have_value('6')
            expect(page.locator('#steps')).to_be_disabled()
            buf=io.BytesIO();Image.new('RGB',(128,128),'blue').save(buf,format='PNG')
            page.locator('#references').set_input_files({'name':'reference.png','mimeType':'image/png','buffer':buf.getvalue()})
            editor=page.locator('[contenteditable=true]').first
            editor.fill('穿着图2的服装。')
            expect(page.locator('#generate')).to_be_disabled();expect(page.locator('#referenceError')).to_be_visible()
            expect(page.locator('#referenceError')).to_contain_text('Picture 2')
            editor.fill('把图1中的衣服改成蓝色。')
            expect(page.locator('#referenceError')).to_be_hidden();expect(page.locator('#generate')).to_be_enabled()
            browser.close()
    finally:server.shutdown()
