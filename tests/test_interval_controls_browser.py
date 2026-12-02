"""真实播放器与一小时 MP4 验证跨 iframe 空格、滚动条和缩放后调时。"""
import json
import subprocess
import pytest
import threading
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect,sync_playwright
from scripts.segment_workbench_preview import PreviewHandler,ROOT


def test_interval_keyboard_zoom_scroll_and_restore(tmp_path):
    source=tmp_path/'hour.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=blue:size=96x64:rate=2:duration=3600',
                    '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',str(source)],check=True,capture_output=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    out=ROOT/'.tmp/interval-controls';out.mkdir(parents=True,exist_ok=True);evidence=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            for scope in ('video','clone'):
                page=browser.new_page(viewport={'width':1280,'height':900});errors=[];writes=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('request',lambda req:writes.append(req.url) if req.method not in ('GET','HEAD') else None)
                page.goto(f'http://127.0.0.1:{server.server_port}/'+('?page=clone' if scope=='clone' else ''))
                view=page.frame_locator('.clone-center-frame') if scope=='clone' else page
                def import_source():
                    expect(view.locator('[data-ie-detect-shots]')).to_be_visible()
                    if scope=='clone':view.locator('[data-mixed-files]').set_input_files(source)
                    else:
                        with page.expect_file_chooser() as choosing:view.locator('.ie-side-tabs .asset-preview').first.click()
                        choosing.value.set_files(source)
                    expect(view.locator('.ie-subtitle')).to_contain_text('3600.00 秒')
                import_source()
                while view.locator('.ie-list [data-ie-select]').count():view.locator('[data-ie-delete]').click()
                for start,end in ((5,8),(1800,1803),(3595,3599)):
                    view.locator('[data-ie-add]').click()
                    view.locator('[data-ie-start]').fill(str(start));view.locator('[data-ie-end]').fill(str(end))
                    view.locator('.ie-prompt-label .reference-editor').fill('编辑本区间并保留动作')
                view.locator('.ie-list [data-ie-select]').nth(1).click()
                media=view.locator('#video' if scope=='clone' else '.preview-media')
                media.evaluate('el=>el.pause()')
                expect(media).to_have_js_property('currentTime',1800)
                page.mouse.move(10,25)
                page.keyboard.press('Space');expect(media).to_have_js_property('paused',False)
                page.keyboard.press('Space');expect(media).to_have_js_property('paused',True)
                paused_time=media.evaluate('el=>el.currentTime')
                page.keyboard.press('Space');expect(media).to_have_js_property('paused',False)
                assert media.evaluate('el=>el.currentTime')>=paused_time
                page.keyboard.press('Space');expect(media).to_have_js_property('paused',True)
                # 焦点在父页面顶部时，克隆 iframe 仍可播放；重复 keydown 不反复切换。
                page.mouse.click(15,25)
                page.keyboard.down('Space');page.keyboard.down('Space');page.keyboard.up('Space')
                expect(media).to_have_js_property('paused',False)
                page.keyboard.press('Space');expect(media).to_have_js_property('paused',True)
                view.locator('[data-ie-end]').focus();page.keyboard.press('Space')
                expect(media).to_have_js_property('paused',False)
                page.keyboard.press('Space');expect(media).to_have_js_property('paused',True)
                prompt=view.locator('.ie-prompt-label .reference-editor');prompt.fill('前半后半')
                page.keyboard.press('ArrowLeft');page.keyboard.press('ArrowLeft');page.keyboard.press('Space')
                expect(view.locator('[data-ie-instruction]')).to_have_value('前半 后半')
                expect(media).to_have_js_property('paused',True)

                viewport=view.locator('.ie-timeline-scroll')
                metrics=viewport.evaluate('el=>({width:el.clientWidth,scroll:el.scrollWidth,height:el.clientHeight,outer:el.offsetHeight})')
                assert metrics['scroll']>metrics['width']*10
                viewport.evaluate('el=>{el.scrollLeft=0;}')
                # 用真实鼠标拖动常驻滚动条滑块，避免系统隐藏原生滚动条。
                box=view.locator('.ie-scrollbar').bounding_box();thumb=view.locator('.ie-scrollbar-thumb').bounding_box()
                y=thumb['y']+thumb['height']/2
                page.screenshot(path=str(out/f'{scope}-before-scrollbar.png'))
                page.mouse.move(thumb['x']+thumb['width']/2,y);page.mouse.down()
                page.mouse.move(box['x']+box['width']*.55,y,steps=12);page.mouse.up()
                assert viewport.evaluate('el=>el.scrollLeft')>1000,{'metrics':metrics,'box':box,'thumb':thumb,'y':y}
                view.locator('[data-ie-locate]').click()
                assert viewport.evaluate('el=>el.scrollLeft')>10000
                before=view.locator('[data-ie-end]').input_value()
                view.locator('[data-ie-zoom]').evaluate("el=>{el.value='80';el.dispatchEvent(new Event('input',{bubbles:true}));}")
                page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                assert view.locator('[data-ie-end]').input_value()==before
                pps=view.locator('.ie-track').evaluate('el=>el.getBoundingClientRect().width/3600')
                assert pps>20,{'errors':errors,'geometry':viewport.evaluate("el=>[el,el.querySelector('.ie-timeline-canvas'),el.querySelector('.ie-track')].map(e=>({tag:e.className,width:e.getBoundingClientRect().width,style:e.getAttribute('style'),css:getComputedStyle(e).width,max:getComputedStyle(e).maxWidth}))")}
                row_id=view.locator('.ie-list [data-ie-select]').nth(1).get_attribute('data-ie-select')
                edge=view.locator(f'.ie-block[data-ie-id="{row_id}"] [data-ie-edge=end]')
                edge_box=edge.bounding_box()
                port_box=viewport.bounding_box()
                assert port_box['x']<=edge_box['x']<=port_box['x']+port_box['width'],{'edge':edge_box,'viewport':port_box,'pps':pps,'scroll':viewport.evaluate('el=>el.scrollLeft')}
                page.mouse.move(edge_box['x']+edge_box['width']/2,edge_box['y']+edge_box['height']/2)
                page.mouse.down();page.mouse.move(edge_box['x']+edge_box['width']/2+pps*.5,edge_box['y']+edge_box['height']/2,steps=8);page.mouse.up()
                expect(view.locator('[data-ie-end]')).to_have_value('1803.50')
                assert view.locator('.ie-list [data-ie-select] > span:nth-child(2)').all_text_contents()==['5.00–8.00s','1800.00–1803.50s','3595.00–3599.00s']
                # 刻度 DOM 只覆盖可视范围，而非一小时全片数十万个节点。
                assert view.locator('.ie-ticks > span').count()<30
                page.screenshot(path=str(out/f'{scope}-zoomed.png'))
                previous_left=viewport.evaluate('el=>el.scrollLeft')
                scroll_box=viewport.bounding_box();page.mouse.move(scroll_box['x']+scroll_box['width']/2,scroll_box['y']+20)
                page.keyboard.down('Shift');page.mouse.wheel(0,200);page.keyboard.up('Shift')
                viewport.element_handle().owner_frame().wait_for_function(f"document.querySelector('.ie-timeline-scroll').scrollLeft>{previous_left}")
                view.locator('[data-ie-zoom-fit]').click()
                assert viewport.evaluate('el=>el.scrollWidth-el.clientWidth')<=1
                fit_width=view.locator('.ie-track').evaluate('el=>el.getBoundingClientRect().width')
                view.locator('[data-ie-zoom-in]').click()
                assert view.locator('.ie-track').evaluate('el=>el.getBoundingClientRect().width')>fit_width*1.4
                view.locator('[data-ie-zoom-out]').click()
                assert viewport.evaluate('el=>el.scrollWidth-el.clientWidth')<=1
                # Ctrl + 滚轮只缩放时间轴，不改变浏览器页面比例。
                scroll_box=viewport.bounding_box();page.mouse.move(scroll_box['x']+scroll_box['width']/2,scroll_box['y']+20)
                ratio=viewport.evaluate('()=>devicePixelRatio')
                page.keyboard.down('Control');page.mouse.wheel(0,-300);page.keyboard.up('Control')
                viewport.element_handle().owner_frame().wait_for_function(f"document.querySelector('.ie-track').getBoundingClientRect().width>{fit_width*1.5}")
                assert viewport.evaluate('()=>devicePixelRatio')==ratio
                view.locator('[data-ie-zoom]').evaluate("el=>{el.value='80';el.dispatchEvent(new Event('input',{bubbles:true}));}")
                view.locator('[data-ie-locate]').click()
                assert viewport.evaluate('el=>el.scrollLeft')>10000
                page.reload();import_source()
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(3)
                expect(view.locator('[data-ie-end]')).to_have_value('1803.50')
                assert viewport.evaluate('el=>el.scrollLeft')>10000
                # 窄、低窗口中的新控件仍可访问，页面不出现整体横向溢出。
                for width,height in ((872,894),(1280,720)):
                    page.set_viewport_size({'width':width,'height':height})
                    page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                    geometry=view.locator('.interval-editor').evaluate('''el=>{const b=el.getBoundingClientRect();return {bottom:b.bottom,height:innerHeight,scroll:document.documentElement.scrollWidth,width:innerWidth,clips:[...el.querySelectorAll('.ie-zoom-controls button,.ie-zoom-controls input,[data-ie-plan]')].filter(e=>{const r=e.getBoundingClientRect();return r.right>b.right+1||r.left<b.left-1||r.bottom>b.bottom+1}).map(e=>e.outerHTML)}}''')
                    assert geometry['bottom']<=geometry['height']+1 and geometry['scroll']<=geometry['width'] and not geometry['clips'],geometry
                    page.screenshot(path=str(out/f'{scope}-{width}x{height}.png'))
                assert not errors,errors
                assert not writes,writes
                evidence.append({'scope':scope,'duration':3600,'space_parent_and_iframe':True,'typing_preserved':True,'draggable_scrollbar':True,'zoomed_drag_end':1803.5,'restored':True})
                page.close()
            browser.close()
        (out/'verification.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:server.shutdown()


def test_timeline_drag_snaps_and_marks_only_overlap():
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':960})
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            blocks=page.locator('.ie-track .ie-block')
            expect(blocks).to_have_count(2)
            expect(blocks.nth(1)).to_be_visible()
            b=blocks.nth(1).locator('.ie-block-select')
            b.click()
            expect(page.locator('[data-ie-start]')).to_have_value('4.00')
            pps=blocks.nth(1).bounding_box()['width']/2
            box=b.bounding_box()
            x,y=box['x']+box['width']/2,box['y']+box['height']/2
            page.mouse.move(x,y)
            page.mouse.down()
            page.mouse.move(x-pps+4,y,steps=8)
            expect(page.locator('[data-ie-start]')).to_have_value('3.00')
            expect(page.locator('[data-ie-end]')).to_have_value('5.00')
            overlap=page.locator('.ie-overlaps span')
            expect(overlap).to_have_count(0)
            page.mouse.move(x-1.5*pps,y,steps=8)
            expect(overlap).to_have_count(1)
            assert abs(overlap.bounding_box()['width']-.5*pps)<2
            page.mouse.up()
            expect(overlap).to_have_count(1)
            expect(page.locator('[data-ie-plan]')).to_be_enabled()
            page.locator('[data-ie-plan]').click()
            dialog=page.locator('dialog[open]')
            expect(dialog.locator('[data-ie-window-edit]')).to_have_count(2)
            dialog.locator('[data-ie-close]').first.click()
            assert abs(float(page.locator('[data-ie-end]').input_value())-
                       float(page.locator('[data-ie-start]').input_value())-2)<.01
            a=blocks.nth(0).locator('.ie-block-select')
            a.click()
            for index, edge, direction in ((0, 'end', -1), (1, 'start', 1)):
                if index == 1:
                    b.click()
                handle=blocks.nth(index).locator(f'[data-ie-edge="{edge}"]')
                assert handle.evaluate("""el => {
                    const box=el.getBoundingClientRect();
                    return document.elementFromPoint(box.x+box.width/2,box.y+box.height/2)===el;
                }""")
                assert handle.evaluate("el => getComputedStyle(el).zIndex")=="4"
                rect=handle.bounding_box()
                hx,hy=rect['x']+rect['width']/2,rect['y']+rect['height']/2
                field=page.locator(f'[data-ie-{edge}]')
                before=float(field.input_value())
                page.mouse.move(hx,hy)
                page.mouse.down()
                page.mouse.move(hx+direction*.125*pps,hy,steps=4)
                page.mouse.up()
                assert (float(field.input_value())-before)*direction>.05
                expect(overlap).to_have_count(1)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("mode, draft_enabled, advanced", [
    ("advanced", False, True),
    (None, True, True),
    ("simple", True, False),
    (None, None, False),
])
def test_saved_editor_startup_keeps_navigation_interactive(mode, draft_enabled, advanced):
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':960})
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            bridge=(ROOT/'scripts/segment-workbench-preview-bridge.js').read_text(encoding='utf8')
            bridge=bridge.replace('window.MinimaxSegmentDemo = true;', 'window.MinimaxSegmentDemo = false;')
            page.route('**/_segment-demo/bridge.js',lambda route:route.fulfill(body=bridge,content_type='text/javascript'))
            url=f'http://127.0.0.1:{server.server_port}/'
            # 首次只打开同源静态资源，写入旧版偏好与草稿，再连续两次加载应用。
            page.goto(url+'demo-runtime.js')
            draft_key='minimax.intervals.v1.video.new'
            mode_key='minimax.editor-mode.v1.video'
            segment={"id":"legacy-a","name":"A","target":"","instruction":"保留旧草稿",
                     "refs":[],"preserve":[],"start":0,"end":1,"operation":"自定义"}
            draft={"version":1,"enabled":draft_enabled,"segments":[segment],"selected":"legacy-a"}
            if draft_enabled is not None:
                page.evaluate("([key,value])=>localStorage.setItem(key,JSON.stringify(value))",[draft_key,draft])
            if mode:
                page.evaluate("([key,value])=>localStorage.setItem(key,value)",[mode_key,mode])
            for _ in range(2):
                page.goto(url)
                page.locator('.dock [data-target="workbench"]').click()
                toggle=page.locator('.editor-mode-slot [data-ie-mode="segments"]')
                expect(toggle).to_have_attribute('aria-pressed',str(advanced).lower())
                if advanced:
                    expect(page.locator('.ie-track')).to_be_visible()
                for target in ('settings','works'):
                    page.locator(f'.dock [data-target="{target}"]').click()
                    expect(page.locator(f'[data-page="{target}"]')).to_have_class('page active')
                assert page.evaluate("key=>localStorage.getItem(key)",mode_key)==mode
                if draft_enabled is not None:
                    saved=page.evaluate("key=>JSON.parse(localStorage.getItem(key))",draft_key)
                    assert saved["segments"]==[segment]
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
