"""在隔离服务运行真实桌面源码，核验两个页面的分段编辑，不启动模型。"""
import json
import threading
import subprocess
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from scripts.segment_workbench_preview import PreviewHandler

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '.tmp/interval-workbench'


def test_video_advanced_creation_inputs_share_detail_panel():
    OUT.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1280,'height':900});errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            expect(page.locator('.ie-list [data-ie-select]')).to_have_count(2)
            original_prompt=page.locator('.work-prompt').element_handle();original_button=page.locator('.generate').element_handle()
            expect(page.locator('.ie-detail .generate')).to_be_visible()
            assert original_button.evaluate('el=>!!el.closest(".ie-input-actions")')
            expect(page.locator('.ie-assets-dock .work-prompt,.ie-assets-dock .generate')).to_have_count(0)
            # 用户截图对应的无主源状态，仍需提供全局需求，但编辑器只在右下出现。
            page.locator('.clear-creation-input').click()
            expect(page.locator('.ie-subtitle')).to_contain_text('从零创作')
            expect(page.locator('[data-ie-input-tab=global]')).to_be_visible()
            expect(page.locator('.ie-global-inputs .reference-editor')).to_be_visible()
            page.locator('.ie-global-inputs .reference-editor').fill('全局场景与动作要求')
            page.locator('[data-ie-add]').click()
            expect(page.locator('.ie-prompt-label .reference-editor')).to_be_visible()
            page.locator('.ie-prompt-label .reference-editor').fill('只对当前区间修改服装')
            page.locator('[data-ie-input-tab=global]').click()
            expect(page.locator('.ie-global-inputs .work-prompt')).to_have_value('全局场景与动作要求')
            expect(page.locator('.ie-prompt-label')).to_be_hidden()
            page.locator('[data-ie-input-tab=segment]').click()
            expect(page.locator('[data-ie-instruction]')).to_have_value('只对当前区间修改服装')
            expect(page.locator('[data-ie-title]')).to_contain_text('A 段')
            preserve_camera=page.locator('.ie-input-head [data-ie-preserve][value="镜头"]')
            page.locator('.ie-input-head').screenshot(path=str(OUT/'video-preserve-row.png'))
            expect(preserve_camera).to_be_hidden()
            expect(preserve_camera).to_be_checked()
            page.locator('.ie-detail .generate').click()
            expect(page.locator('.ie-generation-dialog')).to_be_visible()
            expect(page.locator('.ie-generation-dialog')).to_contain_text('全局创作')
            page.locator('.ie-generation-dialog [data-ie-close]').last.click()
            with page.expect_file_chooser() as choosing:page.locator('.ie-assets-dock .add-asset').click()
            choosing.value.set_files(ROOT/'prototypes/clone-center/assets/reference-example.jpg')
            page.locator('[data-ie-input-tab=global]').click()
            page.locator('.ie-global-inputs .reference-editor').fill('全局场景与动作要求 @')
            expect(page.locator('.ie-global-inputs .mention-menu.open')).to_be_visible()
            page.locator('.ie-global-inputs .mention-menu button').first.click()
            global_text=page.locator('.work-prompt').input_value()
            assert '<Picture 1>' in global_text
            expect(page.locator('[data-ie-instruction]')).to_have_value('只对当前区间修改服装')
            mode=page.locator('.editor-mode-slot [data-ie-scope=video]')
            mode.locator('[data-ie-mode=single]').click()
            expect(page.locator('.workbench > .rail:first-child .prompt-editor-wrap .reference-editor')).to_be_visible()
            expect(page.locator('.workbench > .rail:first-child .generate')).to_be_visible()
            assert original_prompt.evaluate('el=>el===document.querySelector(".work-prompt")')
            assert original_button.evaluate('el=>el===document.querySelector(".generate")')
            expect(page.locator('.work-prompt')).to_have_value(global_text)
            mode.locator('[data-ie-mode=segments]').click()
            expect(page.locator('.ie-detail .generate')).to_be_visible()
            expect(page.locator('.ie-input-head [data-ie-preserve][value="镜头"]')).to_be_checked()
            expect(page.locator('.ie-assets-dock .work-prompt,.ie-assets-dock .generate')).to_have_count(0)
            for width,height in ((1440,900),(1280,720),(872,894)):
                page.set_viewport_size({'width':width,'height':height})
                page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                for tab in ('global','segment'):
                    page.locator(f'[data-ie-input-tab={tab}]').click()
                    data=page.locator('.interval-editor').evaluate('''el=>{const b=el.getBoundingClientRect();const button=el.querySelector('.generate').getBoundingClientRect();return {bottom:b.bottom,height:innerHeight,right:button.right,limit:b.right,buttonBottom:button.bottom}}''')
                    assert data['bottom']<=data['height']+1 and data['right']<=data['limit']+1 and data['buttonBottom']<=data['bottom']+1,data
                    if tab=='global':page.screenshot(path=str(OUT/f'video-global-inputs-{width}-{height}.png'))
                    if tab=='segment':
                        expect(page.locator('.ie-preserve')).to_be_hidden()
                        assert page.locator('[data-ie-preserve]:checked').count()==3
                page.screenshot(path=str(OUT/f'video-merged-inputs-{width}-{height}.png'))
            assert not errors,errors
            browser.close()
    finally:server.shutdown()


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
            expect(page.locator('.ie-list [data-ie-select]')).to_have_count(2)
            expect(page.locator('.preview-media')).to_be_visible()
            page.wait_for_function("document.querySelector('.preview-media').readyState>=2")
            assert float(page.locator('.duration-input').input_value()) > 15
            for scope in ('video', 'clone'):
                if scope == 'clone':
                    page.locator('.dock [data-target=clone]').click()
                    view = page.frame_locator('.clone-center-frame')
                    expect(view.locator('.ie-list [data-ie-select]')).to_have_count(2)
                else:
                    view = page
                editor = view.locator('.interval-editor')
                mode=page.locator(f'.editor-mode-slot .ie-page-toolbar[data-ie-scope="{scope}"]')
                expect(mode).to_be_visible()
                bounds=mode.bounding_box();run=page.locator('.platform-run-switch').bounding_box()
                assert bounds['x']+bounds['width']<=run['x']+1
                assert abs(bounds['y']+bounds['height']/2-run['y']-run['height']/2)<2
                expect(view.locator('.pagehead > .ie-page-toolbar' if scope=='clone' else '[data-page=workbench] > .ie-page-toolbar')).to_have_count(0)
                rows = editor.locator('.ie-list [data-ie-select]')
                panel = view.locator('#assetsPanel' if scope == 'clone' else '.ie-assets-dock > .rail')
                panel_handle = panel.element_handle()
                assert panel_handle.evaluate('el=>!!el.closest(".ie-assets-dock")')
                task_panel=view.locator('#queuePanel' if scope=='clone' else '.ie-tasks-dock > .rail')
                task_handle=task_panel.element_handle()
                view.locator('[data-ie-panel=tasks]').click()
                expect(panel).to_be_hidden()
                expect(task_panel).to_be_visible()
                assert task_handle.evaluate('el=>!!el.closest(".ie-tasks-dock")')
                page.screenshot(path=str(OUT/f'{scope}-tasks-tab.png'))
                view.locator('[data-ie-panel=assets]').click()
                expect(panel).to_be_visible()
                original_colors = rows.evaluate_all('els=>els.map(el=>getComputedStyle(el).getPropertyValue("--ie-segment-color"))')
                editor.locator('[data-ie-add]').click()
                expect(rows).to_have_count(3)
                colors = rows.evaluate_all('els=>els.map(el=>getComputedStyle(el).getPropertyValue("--ie-segment-color"))')
                assert len(set(colors)) == 3
                assert colors[:2] == original_colors
                editor.locator('[data-ie-delete]').click()
                expect(rows).to_have_count(2)
                # 右下素材池中的图片名称直接绑定本段，不改写隐藏的全局要求。
                global_input = view.locator('#supplement' if scope == 'clone' else '.work-prompt')
                original_prompt = global_input.input_value()
                caption = panel.locator('[data-material-reference]' if scope == 'clone' else '.asset-caption')
                image_caption = caption.filter(has_text='图片1').first
                image_caption.click()
                expect(editor.locator('[data-ie-reference]').nth(0)).not_to_be_checked()
                image_caption.click()
                expect(editor.locator('[data-ie-reference]').nth(0)).to_be_checked()
                assert global_input.input_value() == original_prompt
                rows.nth(1).click()
                assert editor.locator('[data-ie-operation]').input_value() == '服装'
                expect(editor.locator('[data-ie-reference]').nth(1)).to_be_checked()
                editor.locator('.ie-prompt-label .reference-editor').fill('B段单独要求：参考图片2，只修改外套。')
                rows.nth(0).click()
                assert '图片 1' in editor.locator('[data-ie-instruction]').input_value()
                rows.nth(1).click()
                assert editor.locator('[data-ie-instruction]').input_value().startswith('B段单独要求')
                editor.locator('[data-ie-start]').fill('2')
                expect(editor.locator('[data-ie-errors]')).to_contain_text('重叠')
                expect(editor.locator('[data-ie-plan]')).to_be_disabled()
                editor.locator('[data-ie-start]').fill('4')
                editor.locator('[data-ie-end]').fill('4')
                expect(editor.locator('[data-ie-errors]')).to_contain_text('有效的起止时间')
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
                dialog = view.locator('.ie-generation-dialog')
                expect(dialog).to_be_visible()
                expect(dialog.locator(':scope > ol > li')).to_have_count(5)
                expect(dialog).to_contain_text('保留原片')
                page.screenshot(path=str(OUT / f'{scope}-plan.png'))
                dialog.locator('[data-ie-close]').last.click()
                editor.locator('[data-ie-output]').select_option('selected')
                editor.locator('[data-ie-plan]').click()
                expect(dialog.locator(':scope > ol > li')).to_have_count(2)
                expect(dialog).to_contain_text('4.00 秒')
                dialog.locator('[data-ie-close]').last.click()
                editor.locator('[data-ie-output]').select_option('full')
                # 原整段入口及原有参数仍能恢复。
                mode.locator('[data-ie-mode=single]').click()
                expect(editor.locator('.ie-body')).to_be_hidden()
                expect(editor).to_be_hidden()
                assert not panel_handle.evaluate('el=>!!el.closest(".ie-assets-dock")')
                assert not task_handle.evaluate('el=>!!el.closest(".ie-tasks-dock")')
                expect(view.locator('.ie-side-tabs')).to_be_hidden()
                page.screenshot(path=str(OUT / f'{scope}-simple.png'))
                if scope == 'clone':
                    expect(view.locator('#materialEditor')).to_be_visible()
                    expect(view.locator('.timelinewrap')).to_be_visible()
                else:
                    expect(view.locator('.duration-input')).to_be_enabled()
                    assert view.locator('.duration-input').input_value() == '12'
                mode.locator('[data-ie-mode=segments]').click()
                expect(editor.locator('.ie-body')).to_be_visible()
                assert panel_handle.evaluate('el=>!!el.closest(".ie-assets-dock")')
                assert rows.evaluate_all('els=>els.map(el=>getComputedStyle(el).getPropertyValue("--ie-segment-color"))') == original_colors
                # 覆盖常见桌面尺寸，检查按钮和素材引用完整地处于编辑器内。
                for width, height in ((1440, 1000), (1440, 900), (1280, 800), (1152, 768), (1280, 720), (872, 894)):
                    page.set_viewport_size({'width': width, 'height': height})
                    page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                    data = editor.evaluate('''el=>{const b=el.getBoundingClientRect();return {width:innerWidth,height:innerHeight,bottom:b.bottom,scroll:document.documentElement.scrollWidth,clips:[...el.querySelectorAll('button,input,select,textarea')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&(r.right>b.right+1||r.left<b.left-1||r.bottom>b.bottom+1)}).map(e=>e.outerHTML.slice(0,100))}}''')
                    assert not data['clips'], data
                    assert data['scroll'] <= data['width'], data
                    assert data['bottom'] <= data['height'] + 1, data
                    pool = view.locator('.ie-side-tabs').bounding_box()
                    detail = editor.locator('.ie-detail').bounding_box()
                    timeline=editor.locator('.ie-overview').bounding_box()
                    preview=view.locator('.workspace' if scope=='clone' else '.workbench > .canvas').bounding_box()
                    assert pool['x']+pool['width'] <= preview['x']+1
                    assert pool['y'] < timeline['y'] and timeline['width'] > detail['width']
                    assert pool['width'] >= 290
                    if scope == 'clone':
                        # 两张参考图和移除/排序操作须完整可见，不再被生成按钮遮住。
                        guide = panel.locator('.guide-scroll').bounding_box()
                        last_action = panel.locator('[data-material-remove]').last.bounding_box()
                        assert last_action['y'] + last_action['height'] <= guide['y'] + guide['height'] + 1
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
                    editor.locator('.ie-prompt-label .reference-editor').fill('新段：保持镜头动作，按描述创作。')
                    expect(editor.locator('[data-ie-plan]')).to_be_enabled()
            assert not errors, errors
            assert not writes, writes
            page.reload()
            expect(page.locator('.ie-list [data-ie-select]')).to_have_count(2)
            page.locator('.ie-list [data-ie-select]').nth(1).click()
            assert page.locator('[data-ie-instruction]').input_value().startswith('B段单独要求')
            page.locator('[data-ie-panel=tasks]').click()
            page.reload()
            expect(page.locator('[data-ie-panel=tasks]')).to_have_attribute('aria-selected','true')
            expect(page.locator('.ie-tasks-dock > .rail')).to_be_visible()
            page.locator('[data-ie-panel=assets]').click()
            page.locator('.editor-mode-slot [data-ie-scope=video] [data-ie-mode=single]').click()
            page.reload()
            expect(page.locator('.ie-subtitle')).to_contain_text('露营动作.mp4')
            expect(page.locator('.interval-editor')).to_be_hidden()
            expect(page.locator('.editor-mode-slot [data-ie-scope=video] [data-ie-mode=single]')).to_have_attribute('aria-pressed','true')
            expect(page.locator('.workbench > .rail:first-child .asset-grid')).to_be_visible()
            (OUT / 'verification.json').write_text(json.dumps({'errors': errors, 'writes': writes, 'layout': evidence, 'source': str(ROOT)}, ensure_ascii=False, indent=2), encoding='utf-8')
            browser.close()
    finally:
        server.shutdown()


def test_clone_mixed_selection_and_nested_drop():
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1280,'height':850})
            errors=[];writes=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('request',lambda req:writes.append(req.url) if req.method!='GET' else None)
            page.goto(f'http://127.0.0.1:{server.server_port}/?page=clone')
            view=page.frame_locator('.clone-center-frame')
            expect(view.locator('.clone-mixed-input')).to_be_visible()
            video_handle=view.locator('#uploadVideo').element_handle()
            with page.expect_file_chooser() as choosing:
                view.locator('[data-mixed-add]').click()
            choosing.value.set_files([ROOT/'prototypes/clone-center/assets/sample.mp4',ROOT/'prototypes/clone-center/assets/reference-example.jpg'])
            expect(view.locator('[data-mixed-count]')).to_have_text('视频 1 · 图片 3/9')
            expect(view.locator('[data-mixed-replace]')).to_have_text('sample.mp4')
            # 拖到混合区内原视频按钮上也必须接收图片，不能落入旧的仅视频处理器。
            view.locator('#uploadVideo').evaluate('''el=>{const bytes=Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jL1sAAAAASUVORK5CYII='),c=>c.charCodeAt(0));const transfer=new DataTransfer();transfer.items.add(new File([bytes],'dropped.png',{type:'image/png'}));el.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:transfer}));}''')
            expect(view.locator('[data-mixed-count]')).to_have_text('视频 1 · 图片 4/9')
            expect(view.locator('[data-mixed-replace]')).to_have_text('sample.mp4')
            page.locator('.editor-mode-slot [data-ie-scope=clone] [data-ie-mode=single]').click()
            expect(view.locator('.clone-mixed-input')).to_be_hidden()
            assert video_handle.evaluate('el=>!!el.closest(".video-reference")')
            expect(view.locator('.reference-assets #materialSlots .material-card')).to_have_count(4)
            page.locator('.editor-mode-slot [data-ie-scope=clone] [data-ie-mode=segments]').click()
            assert video_handle.evaluate('el=>!!el.closest(".clone-mixed-grid")')
            video_bytes=(ROOT/'prototypes/clone-center/assets/sample.mp4').read_bytes()
            view.locator('[data-mixed-files]').set_input_files([{'name':name,'mimeType':'video/mp4','buffer':video_bytes} for name in ('one.mp4','two.mp4')])
            expect(view.locator('#toast')).to_contain_text('一个主源视频')
            expect(view.locator('[data-mixed-replace]')).to_have_text('sample.mp4')
            expect(view.locator('[data-mixed-count]')).to_have_text('视频 1 · 图片 4/9')
            assert not errors,errors
            assert not writes,writes
            page.screenshot(path=str(OUT/'clone-mixed-selection.png'))
            browser.close()
    finally:
        server.shutdown()


def test_interval_mentions_are_scoped_and_follow_material_ids():
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            for scope in ('video','clone'):
                page=browser.new_page(viewport={'width':1280,'height':850})
                errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}/'+('?page=clone' if scope=='clone' else ''))
                view=page.frame_locator('.clone-center-frame') if scope=='clone' else page
                editor=view.locator('.interval-editor')
                expect(editor.locator('.ie-list [data-ie-select]')).to_have_count(2)
                surface=editor.locator('.ie-prompt-label .reference-editor')
                protocol=editor.locator('[data-ie-instruction]')
                menu=editor.locator('.ie-prompt-label .mention-menu')
                global_prompt=view.locator('#supplement' if scope=='clone' else '.work-prompt').input_value()
                editor.locator('[data-ie-reference]').first.uncheck()
                surface.fill('将@视频')
                expect(menu.locator('[role=option]')).to_have_count(1)
                surface.press('Enter')
                expect(protocol).to_have_value('将<Video 1> ')
                surface.press('End');page.keyboard.insert_text('的人物换成@服装')
                expect(menu.locator('[role=option]')).to_have_count(1)
                page.screenshot(path=str(OUT/f'{scope}-mention-menu.png'))
                surface.press('Enter')
                expect(protocol).to_have_value('将<Video 1> 的人物换成<Picture 2> ')
                expect(editor.locator('[data-ie-reference]').nth(1)).to_be_checked()
                expect(surface.locator('.reference-token')).to_have_count(2)
                picture_id=surface.locator('.reference-token').last.get_attribute('data-asset-id')
                surface.locator('.reference-token').last.click()
                expect(editor.locator('.reference-preview')).to_be_visible()
                editor.locator('.reference-preview button').click()
                editor.locator('.ie-list [data-ie-select]').nth(1).click()
                assert '换成<Picture 2>' not in protocol.input_value()
                editor.locator('.ie-list [data-ie-select]').nth(0).click()
                expect(protocol).to_have_value('将<Video 1> 的人物换成<Picture 2> ')
                assert view.locator('#supplement' if scope=='clone' else '.work-prompt').input_value()==global_prompt
                # 改变素材编号后，文字和卡片仍绑定原来的资产。
                if scope=='clone':
                    view.locator('[data-material-move$=":1"]').first.click()
                else:
                    cards=view.locator('.ie-side-tabs [data-asset-id]')
                    cards.nth(1).drag_to(cards.nth(2))
                expect(protocol).to_have_value('将<Video 1> 的人物换成<Picture 1> ')
                expect(surface.locator('.reference-token').last).to_have_attribute('data-asset-id',picture_id)
                editor.locator('[data-ie-plan]').click()
                dialog=view.locator('.ie-generation-dialog')
                expect(dialog).to_contain_text('视频1')
                assert '<Picture' not in dialog.inner_text()
                dialog.locator('[data-ie-close]').last.click()
                # 演示素材恢复默认顺序，持久清单仍能按资产 ID 恢复正确引用。
                page.reload()
                expect(editor.locator('.ie-list [data-ie-select]')).to_have_count(2)
                expect(surface.locator('.reference-token').last).to_have_attribute('data-asset-id',picture_id)
                expect(protocol).to_have_value('将<Video 1> 的人物换成<Picture 2> ')
                if scope=='clone':view.locator(f'[data-material-remove="{picture_id}"]').click()
                else:view.locator(f'[data-asset-id="{picture_id}"] .asset-remove').click()
                expect(protocol).to_have_value('将<Video 1> 的人物换成[已移除素材：服装参考.jpg] ')
                expect(editor.locator('[data-ie-plan]')).to_be_disabled()
                expect(surface.locator('.reference-token.is-missing')).to_have_count(1)
                assert not errors,errors
                page.close()
            browser.close()
    finally:
        server.shutdown()


def test_long_source_executes_real_cut_preparation_in_both_pages(tmp_path):
    source=tmp_path/'long-55s.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=96x64:rate=24:duration=55','-an','-c:v','libx264','-preset','ultrafast',str(source)],check=True,capture_output=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            for scope in ('video','clone'):
                page=browser.new_page(viewport={'width':1280,'height':900})
                batch_posts=[]
                page.on('request',lambda request:batch_posts.append(request.url) if request.method=='POST' and request.url.endswith('/interval-batches') else None)
                page.goto(f'http://127.0.0.1:{server.server_port}/'+('?page=clone' if scope=='clone' else ''))
                view=page.frame_locator('.clone-center-frame') if scope=='clone' else page
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(2)
                with page.expect_file_chooser() as choosing:
                    if scope=='clone':view.locator('[data-mixed-add]').click()
                    else:view.locator('.ie-side-tabs .asset-preview').first.click()
                choosing.value.set_files(source)
                expect(view.locator('.ie-subtitle')).to_contain_text('55.00 秒')
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(0)
                view.locator('[data-ie-add]').click()
                view.locator('[data-ie-start]').fill('0');view.locator('[data-ie-end]').fill('55')
                view.locator('.ie-prompt-label .reference-editor').fill('保留 <Video 1> 的动作，按照本段要求修改画面。')
                if scope=='clone':view.locator('#parametersToggle').click()
                view.locator('#steps' if scope=='clone' else '.steps-input').fill('12')
                if scope=='clone':view.locator('#parametersToggle').click()
                view.locator('[data-ie-output]').select_option('selected')
                expect(view.locator('[data-ie-plan]')).to_be_enabled()
                expect(view.locator('.ie-limit-marker')).to_have_count(3)
                view.locator('[data-ie-plan]').click()
                expect(view.locator('.ie-execution-plan')).to_contain_text('45.00–55.00s')
                # 确认窗口已经打开时异步回填了另一源片/参数，已确认方案仍须使用旧快照。
                view.locator('#videoFile' if scope=='clone' else '.asset-file-input').set_input_files(ROOT/'prototypes/clone-center/assets/sample.mp4')
                view.locator('#steps' if scope=='clone' else '.steps-input').evaluate("el=>{el.value='40';el.dispatchEvent(new Event('input',{bubbles:true}));}")
                # 服务端已接受请求但响应丢失：只能查回原批次，不得直接再创建一次。
                def lose_batch_response(route):
                    accepted=route.fetch()
                    assert accepted.status==200
                    route.abort('failed')
                page.route('**/api/clone/interval-batches',lose_batch_response)
                view.locator('.ie-start-batch').click()
                expect(view.locator('[data-ie-recover-submission]')).to_be_visible(timeout=30000)
                view.locator('[data-ie-recover-submission]').click()
                expect(view.locator('.ie-batch-status')).to_contain_text('未调用 H3',timeout=60000)
                expect(view.locator('.ie-batch-status a')).to_have_count(4)
                rows=view.locator('.ie-batch-status a')
                first=rows.first.get_attribute('href')
                response=page.request.get(first,headers={'Range':'bytes=0-15'})
                assert response.status in (200,206)
                assert 'video/mp4' in response.headers['content-type']
                receipt=page.evaluate("scope=>JSON.parse(localStorage.getItem('minimax.interval-receipt.'+scope))",scope)
                batch=page.request.get(receipt['base']+'/api/clone/interval-batches/'+receipt['id']).json()
                assert batch['plan']['duration']==55
                assert batch['request']['settings']['steps']==12
                assert batch['request']['output']=='selected'
                assert len(batch_posts)==1
                page.screenshot(path=str(OUT/f'{scope}-long-source-prepared.png'))
                page.reload()
                recent=page.locator(f'.editor-mode-slot [data-ie-scope="{scope}"] .ie-recent-batch')
                expect(recent).to_be_visible()
                recent.click()
                expect(view.locator('.ie-batch-status')).to_contain_text('未调用 H3',timeout=15000)
                expect(view.locator('.ie-batch-status a')).to_have_count(4)
                assert len(batch_posts)==1,'恢复批次只读状态，不得重复创建生成批次'
                page.close()
            browser.close()
    finally:
        server.shutdown()
