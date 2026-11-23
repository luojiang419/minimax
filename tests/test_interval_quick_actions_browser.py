"""Alt 原生滚轮缩放与按 ID 快捷删除，覆盖视频和克隆共享编辑器。"""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from tests.test_image_studio_viewer_browser import expect, sync_playwright
from scripts.segment_workbench_preview import PreviewHandler, ROOT


@pytest.mark.parametrize('scope', ['video', 'clone'])
def test_alt_wheel_and_segment_delete_keep_selection_and_draft(scope):
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    out=ROOT/'outputs/interval-quick-actions';out.mkdir(parents=True,exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':900})
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{server.server_port}/'+('?page=clone' if scope=='clone' else ''))
            view=page.frame_locator('.clone-center-frame') if scope=='clone' else page
            rows=view.locator('.ie-list [data-ie-select]')
            expect(rows).to_have_count(2)
            viewport=view.locator('.ie-timeline-scroll')
            view.locator('[data-ie-zoom-fit]').click()
            box=viewport.bounding_box();anchor=box['width']*.4
            page.mouse.move(box['x']+anchor,box['y']+15)
            fit=view.locator('.ie-track').evaluate('el=>el.getBoundingClientRect().width')
            ratio=page.evaluate('devicePixelRatio')
            page.keyboard.down('Alt');page.mouse.wheel(0,-300);page.keyboard.up('Alt')
            expect(view.locator('[data-ie-zoom]')).not_to_have_value('0')
            view.locator('.ie-track').evaluate('(el,fit)=>{if(el.getBoundingClientRect().width<=fit*1.5)throw Error("Alt wheel did not zoom")}',fit)
            anchored=viewport.evaluate('(el,x)=>(el.scrollLeft+x)/el.querySelector(".ie-track").getBoundingClientRect().width',anchor)
            assert abs(anchored-.4)<.003
            page.keyboard.down('Alt');page.mouse.wheel(0,300);page.keyboard.up('Alt')
            expect(view.locator('[data-ie-zoom]')).to_have_value('0')
            assert page.evaluate('devicePixelRatio')==ratio
            page.mouse.wheel(0,-200)
            assert view.locator('.ie-track').evaluate('el=>el.getBoundingClientRect().width')==fit
            first=rows.first.get_attribute('data-ie-select');last=rows.last.get_attribute('data-ie-select')
            rows.last.click()
            view.locator(f'[data-ie-remove="{first}"]').click()
            expect(rows).to_have_count(1)
            expect(view.locator(f'.ie-list [data-ie-select="{last}"]')).to_have_attribute('aria-pressed','true')
            page.reload()
            expect(rows).to_have_count(1)
            expect(view.locator(f'.ie-list [data-ie-select="{last}"]')).to_have_attribute('aria-pressed','true')
            view.locator('[data-ie-add]').click()
            expect(rows).to_have_count(2)
            selected=view.locator('.ie-list [data-ie-select][aria-pressed=true]').get_attribute('data-ie-select')
            view.locator(f'[data-ie-remove="{selected}"]').click()
            expect(rows).to_have_count(1)
            expect(view.locator(f'.ie-list [data-ie-select="{last}"]')).to_have_attribute('aria-pressed','true')
            page.screenshot(path=str(out/f'{scope}-delete-button.png'))
            view.locator(f'[data-ie-remove="{last}"]').focus();page.keyboard.press('Enter')
            expect(rows).to_have_count(0)
            expect(view.locator('[data-ie-delete]')).to_be_disabled()
            expect(view.locator('.ie-list')).to_contain_text('没有编辑区间')
            page.reload();expect(rows).to_have_count(0)
            assert not errors,errors
            (out/f'{scope}-verification.json').write_text(json.dumps({'alt_wheel':True,'anchor_preserved':True,'page_zoom_unchanged':True,'plain_wheel_unchanged':True,'delete_nonselected':True,'delete_selected':True,'delete_last_keyboard':True,'draft_restored':True,'errors':errors},indent=2),encoding='utf-8')
            browser.close()
    finally:
        server.shutdown()
