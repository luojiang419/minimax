"""在真实工作台源码验证批量任务演示，不接入模型和用户任务。"""
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from scripts.segment_workbench_preview import PreviewHandler

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/batch-task-demo252'


def test_batch_demo_import_queue_and_compact_layout():
    OUT.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1280,'height':720})
            errors=[];posts=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.on('request',lambda request:posts.append(request.url) if request.method=='POST' else None)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            mode=page.locator('[data-ie-scope=video]')
            mode.locator('[data-ie-mode=batch]').click()
            host=page.locator('.batch-task-demo')
            expect(host).to_be_visible()
            host.locator('[data-bt-example]').click()
            expect(host.locator('tbody tr')).to_have_count(3)
            expect(host.locator('[data-bt-run]')).to_be_enabled()
            evidence=[]
            for width,height in ((1440,900),(1280,720),(872,680),(640,720)):
                page.set_viewport_size({'width':width,'height':height})
                page.wait_for_timeout(100)
                geometry=host.evaluate('''el=>{const r=el.getBoundingClientRect(),footer=el.querySelector('.bt-footer').getBoundingClientRect();return {viewport:[innerWidth,innerHeight],host:{left:r.left,right:r.right,top:r.top,bottom:r.bottom},footerBottom:footer.bottom,scroll:el.scrollWidth-el.clientWidth,documentScroll:document.documentElement.scrollWidth-innerWidth,numberWidths:[...el.querySelectorAll('.bt-parameters input')].map(input=>input.getBoundingClientRect().width)}}''')
                assert geometry['host']['bottom']<=height+1,geometry
                assert geometry['footerBottom']<=height+1,geometry
                assert geometry['scroll']<=1 and geometry['documentScroll']<=1,geometry
                assert min(geometry['numberWidths'])>=55,geometry
                evidence.append(geometry)
                page.screenshot(path=str(OUT/f'workbench-batch-{width}x{height}.png'))
            page.set_viewport_size({'width':1280,'height':720})
            # 导入真实 File 对象；验证乱序、重复与缺号，而非只点击演示数据。
            host.locator('[data-bt-example]').click()
            host.locator('[data-bt-images]').set_input_files({'name':'1-extra.png','mimeType':'image/png','buffer':(ROOT/'prototypes/clone-center/assets/reference-example.jpg').read_bytes()})
            expect(host.locator('[data-bt-validation]')).to_contain_text('图片编号重复')
            expect(host.locator('[data-bt-run]')).to_be_disabled()
            host.get_by_role('button',name='移除 1-extra.png',exact=True).click()
            host.locator('[data-bt-text-file]').set_input_files({'name':'需求.txt','mimeType':'text/plain','buffer':'03\n三号需求\n01\n一号需求'.encode()})
            expect(host.locator('[data-bt-validation]')).to_contain_text('02：缺少需求')
            expect(host.locator('tbody tr').first).to_contain_text('一号需求')
            host.locator('[data-bt-edit-text]').click()
            page.locator('.bt-dialog textarea').fill('03\n三号需求\n02\n二号需求\n01\n一号需求')
            page.get_by_role('button',name='保存并匹配',exact=True).click()
            expect(host.locator('[data-bt-run]')).to_be_enabled()
            host.locator('[data-bt-run]').click()
            expect(host.locator('[data-bt-name]')).to_be_disabled()
            host.locator('[data-bt-pause]').click()
            expect(host.locator('[data-bt-status]')).to_contain_text('已暂停')
            expect(host.locator('[data-bt-pause]')).to_have_text('继续队列')
            host.locator('[data-bt-pause]').click()
            expect(host.locator('[data-bt-status]')).to_contain_text('演示完成',timeout=15000)
            expect(host.locator('[data-bt-progress]')).to_have_text('3 / 3 完成')
            host.locator('[data-bt-archive]').click()
            expect(page.locator('.bt-dialog')).to_contain_text('批量任务/')
            expect(page.locator('.bt-dialog')).to_contain_text('01-优化提示词.txt')
            page.get_by_role('button',name='返回批量任务',exact=True).click()
            mode.locator('[data-ie-mode=single]').click()
            expect(host).to_be_hidden()
            expect(page.locator('.workbench > .rail:first-child')).to_be_visible()
            mode.locator('[data-ie-mode=segments]').click()
            expect(page.locator('.interval-editor')).to_be_visible()
            mode.locator('[data-ie-mode=batch]').click()
            expect(host.locator('[data-bt-progress]')).to_have_text('3 / 3 完成')
            assert not errors,errors
            assert not [url for url in posts if '/api/' in url],posts
            (OUT/'browser-verification.json').write_text(json.dumps({'geometry':evidence,'pageErrors':errors,'generationPosts':posts},ensure_ascii=False,indent=2),encoding='utf-8')
            browser.close()
    finally:
        server.shutdown()
