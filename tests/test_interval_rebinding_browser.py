"""真实编辑器中重新选择图片修复唯一失效引用，不调用生成模型。"""
import threading
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect,sync_playwright
from scripts.segment_workbench_preview import PreviewHandler


def test_explicit_picture_selection_rebinds_missing_interval_reference():
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1280,'height':900})
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            expect(page.locator('.ie-list [data-ie-select]')).to_have_count(2)
            page.locator('.ie-list [data-ie-select]').first.click()
            page.evaluate('''()=>{
                const key=Object.keys(localStorage).find(key=>key.startsWith('minimax.intervals.v1.video.'));
                const saved=JSON.parse(localStorage.getItem(key)),row=saved.segments[0];
                row.refs=['gone'];row.instruction='将前景人物替换为[已移除素材：旧人物.png]的人物';
                row.missing_references=[{id:'gone',assetId:'gone-backend',tag:'<Picture 1>',file:{name:'旧人物.png'}}];
                row.edit_enabled=true;saved.selected=row.id;saved.segments[1].edit_enabled=false;
                localStorage.setItem(key,JSON.stringify(saved));
            }''')
            page.reload()
            expect(page.locator('[data-ie-instruction]')).to_have_value('将前景人物替换为[已移除素材：旧人物.png]的人物')
            expect(page.locator('[data-ie-reference]').first).not_to_be_checked()
            page.locator('[data-ie-reference]').first.check()
            expect(page.locator('[data-ie-instruction]')).to_have_value('将前景人物替换为<Picture 1>的人物')
            page.locator('[data-ie-plan]').click()
            expect(page.locator('.ie-generation-dialog')).to_be_visible()
            expect(page.locator('.ie-execution-plan [data-ie-window-edit]')).to_have_count(1)
            browser.close()
    finally:
        server.shutdown()
