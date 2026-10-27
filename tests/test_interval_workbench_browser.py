"""在隔离服务运行真实桌面源码，核验两个页面的分段编辑，不启动模型。"""
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from scripts.segment_workbench_preview import PreviewHandler

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '.tmp/interval-workbench'


def test_real_workbench_interval_editing():
    OUT.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), PreviewHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    evidence = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            errors = []
            writes = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('request', lambda req: writes.append(req.url) if req.method != 'GET' else None)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            expect(page.locator('.ie-list button')).to_have_count(2)
            expect(page.locator('.preview-media')).to_be_visible()
            page.wait_for_function("document.querySelector('.preview-media').readyState>=2")
            assert float(page.locator('.duration-input').input_value()) > 15
            for scope in ('video', 'clone'):
                if scope == 'clone':
                    page.locator('.dock [data-target=clone]').click()
                    view = page.frame_locator('.clone-center-frame')
                    expect(view.locator('.ie-list button')).to_have_count(2)
                else:
                    view = page
                editor = view.locator('.interval-editor')
                rows = editor.locator('.ie-list button')
                rows.nth(1).click()
                assert editor.locator('[data-ie-operation]').input_value() == '服装'
                expect(editor.locator('[data-ie-reference]').nth(1)).to_be_checked()
                editor.locator('[data-ie-instruction]').fill('B段单独要求：参考图片2，只修改外套。')
                rows.nth(0).click()
                assert '图片 1' in editor.locator('[data-ie-instruction]').input_value()
                rows.nth(1).click()
                assert editor.locator('[data-ie-instruction]').input_value().startswith('B段单独要求')
                editor.locator('[data-ie-start]').fill('2')
                expect(editor.locator('[data-ie-errors]')).to_contain_text('重叠')
                expect(editor.locator('[data-ie-plan]')).to_be_disabled()
                editor.locator('[data-ie-start]').fill('4')
                editor.locator('[data-ie-end]').fill('5')
                expect(editor.locator('[data-ie-errors]')).to_contain_text('2–15 秒')
                editor.locator('[data-ie-end]').fill('6')
                editor.locator('[data-ie-copy]').click()
                expect(rows).to_have_count(3)
                assert editor.locator('[data-ie-start]').input_value() == '6.00'
                editor.locator('[data-ie-delete]').click()
                expect(rows).to_have_count(2)
                rows.nth(0).click()
                edge = editor.locator('[data-ie-edge=end]').first
                edge.focus()
                page.keyboard.press('ArrowRight')
                assert editor.locator('[data-ie-end]').input_value() == '3.04'
                editor.locator('[data-ie-end]').fill('3')
                box = edge.bounding_box()
                width = editor.locator('.ie-track').bounding_box()['width']
                page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
                page.mouse.down()
                page.mouse.move(box['x'] + box['width'] / 2 + width / 15.166667 * .5, box['y'] + box['height'] / 2, steps=5)
                page.mouse.up()
                assert editor.locator('[data-ie-end]').input_value() == '3.50'
                editor.locator('[data-ie-end]').fill('3')
                editor.locator('[data-ie-play]').click()
                media = view.locator('#video' if scope == 'clone' else '.preview-media')
                media.evaluate('el=>el.pause()')
                assert media.evaluate('el=>el.currentTime') >= 1
                editor.locator('[data-ie-plan]').click()
                dialog = view.locator('.interval-plan-dialog')
                expect(dialog).to_be_visible()
                expect(dialog.locator('li')).to_have_count(5)
                expect(dialog).to_contain_text('保留原片')
                page.screenshot(path=str(OUT / f'{scope}-plan.png'))
                dialog.locator('[data-ie-close]').last.click()
                editor.locator('[data-ie-output]').select_option('selected')
                editor.locator('[data-ie-plan]').click()
                expect(dialog.locator('li')).to_have_count(2)
                expect(dialog).to_contain_text('4.00 秒')
                dialog.locator('[data-ie-close]').last.click()
                editor.locator('[data-ie-output]').select_option('full')
                # 原整段入口及原有参数仍能恢复。
                editor.locator('[data-ie-mode=single]').click()
                expect(editor.locator('.ie-body')).to_be_hidden()
                if scope == 'clone':
                    expect(view.locator('#materialEditor')).to_be_visible()
                    expect(view.locator('.timelinewrap')).to_be_visible()
                else:
                    expect(view.locator('.duration-input')).to_be_enabled()
                    assert view.locator('.duration-input').input_value() == '12'
                editor.locator('[data-ie-mode=segments]').click()
                expect(editor.locator('.ie-body')).to_be_visible()
                # 覆盖常见桌面尺寸，检查按钮和素材引用完整地处于编辑器内。
                for width, height in ((1440, 1000), (1440, 900), (1280, 800), (1152, 768)):
                    page.set_viewport_size({'width': width, 'height': height})
                    page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                    data = editor.evaluate('''el=>{const b=el.getBoundingClientRect();return {width:innerWidth,height:innerHeight,bottom:b.bottom,scroll:document.documentElement.scrollWidth,clips:[...el.querySelectorAll('button,input,select,textarea')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&(r.right>b.right+1||r.left<b.left-1||r.bottom>b.bottom+1)}).map(e=>e.outerHTML.slice(0,100))}}''')
                    assert not data['clips'], data
                    assert data['scroll'] <= data['width'], data
                    assert data['bottom'] <= data['height'] + 1, data
                    evidence.append({'scope': scope, 'viewport': [width, height], **data})
                    page.screenshot(path=str(OUT / f'{scope}-{width}-{height}.png'))
                page.set_viewport_size({'width': 1440, 'height': 1000})
                if scope == 'clone':
                    editor.locator('[data-ie-delete]').click()
                    editor.locator('[data-ie-delete]').click()
                    expect(rows).to_have_count(0)
                    expect(editor.locator('[data-ie-plan]')).to_be_disabled()
                    editor.locator('[data-ie-add]').click()
                    expect(rows).to_have_count(1)
                    expect(editor.locator('[data-ie-plan]')).to_be_disabled()
                    editor.locator('[data-ie-instruction]').fill('新段：保持镜头动作，按描述创作。')
                    expect(editor.locator('[data-ie-plan]')).to_be_enabled()
            assert not errors, errors
            assert not writes, writes
            page.reload()
            expect(page.locator('.ie-list button')).to_have_count(2)
            page.locator('.ie-list button').nth(1).click()
            assert page.locator('[data-ie-instruction]').input_value().startswith('B段单独要求')
            (OUT / 'verification.json').write_text(json.dumps({'errors': errors, 'writes': writes, 'layout': evidence, 'source': str(ROOT)}, ensure_ascii=False, indent=2), encoding='utf-8')
            browser.close()
    finally:
        server.shutdown()
