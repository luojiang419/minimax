"""用真实 MP4 和真实工作台核验本机切镜，不连接生成服务。"""
import json
import subprocess
import threading
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect,sync_playwright

from scripts.segment_workbench_preview import PreviewHandler,ROOT


def test_local_shots_edit_preservation_undo_and_cancellation(tmp_path):
    source=tmp_path/'three-shots.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y',
                    '-f','lavfi','-i','color=red:size=160x90:rate=30:duration=2',
                    '-f','lavfi','-i','color=blue:size=160x90:rate=30:duration=2',
                    '-f','lavfi','-i','color=green:size=160x90:rate=30:duration=2',
                    '-filter_complex','[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]','-map','[v]',
                    '-c:v','libx264','-pix_fmt','yuv420p',str(source)],check=True,capture_output=True)
    long_source=tmp_path/'uncut.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=red:size=160x90:rate=24:duration=90',
                    '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',str(long_source)],check=True,capture_output=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    evidence=[];out=ROOT/'.tmp/shot-detection';out.mkdir(parents=True,exist_ok=True)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            for scope in ('video','clone'):
                page=browser.new_page(viewport={'width':1280,'height':900})
                errors=[];writes=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('request',lambda req:writes.append(req.url) if req.method not in ('GET','HEAD') else None)
                page.goto(f'http://127.0.0.1:{server.server_port}/'+('?page=clone' if scope=='clone' else ''))
                view=page.frame_locator('.clone-center-frame') if scope=='clone' else page
                file_input=view.locator('#videoFile' if scope=='clone' else '.asset-file-input')
                def select_source(path):
                    if scope=='clone':
                        expect(view.locator('[data-ie-detect-shots]')).to_be_visible()
                        file_input.set_input_files(path)
                    else:
                        with page.expect_file_chooser() as choosing:view.locator('.ie-side-tabs .asset-preview').first.click()
                        choosing.value.set_files(path)
                if scope=='clone':
                    # 已有源片 URL、没有本地 File 的历史素材也走按需读取，不整片上传。
                    expect(view.locator('[data-ie-detect-shots]')).to_be_visible()
                    view.locator('[data-ie-detect-shots]').click()
                    expect(view.locator('.ie-shot-dialog')).to_be_visible(timeout=20000)
                    view.locator('.ie-shot-dialog [data-shot-close]').last.click()
                    expect(view.locator('.ie-list [data-ie-select]')).to_have_count(2)
                select_source(source)
                expect(view.locator('.ie-subtitle')).to_contain_text('6.00 秒')
                mode=page.locator(f'.editor-mode-slot [data-ie-scope="{scope}"] [data-ie-mode=segments]')
                if mode.get_attribute('aria-pressed')!='true':mode.click()
                while view.locator('.ie-list [data-ie-select]').count():view.locator('[data-ie-delete]').click()
                detect=view.locator('[data-ie-detect-shots]')
                assert view.locator('[data-ie-play]').evaluate('el=>el.nextElementSibling.hasAttribute("data-ie-detect-shots")')
                detect.click()
                expect(view.locator('.ie-status')).to_contain_text('已识别 3 个镜头',timeout=20000)
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(3)
                assert view.locator('.ie-list [data-ie-select] > span:nth-child(2)').all_text_contents()==['0.00–2.00s','2.00–4.00s','4.00–6.00s']
                expect(view.locator('[data-ie-editing=false]')).to_have_count(3)
                view.locator('.ie-list [data-ie-select]').nth(1).click()
                view.locator('.ie-prompt-label .reference-editor').fill('仅修改这个镜头的颜色')
                expect(view.locator('[data-ie-edit-enabled]')).to_be_checked()
                expect(view.locator('[data-ie-editing=true]')).to_have_count(1)
                view.locator('[data-ie-plan]').click()
                expect(view.locator('.ie-execution-plan [data-ie-window-edit]')).to_have_count(1)
                expect(view.locator('.ie-execution-plan')).to_contain_text('原片 2.00–4.00s')
                view.locator('.ie-generation-dialog [data-ie-close]').last.click()
                page.screenshot(path=str(out/f'{scope}-detected.png'))
                for width,height in ((872,894),(1280,720)):
                    page.set_viewport_size({'width':width,'height':height})
                    page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
                    bounds=view.locator('.interval-editor').evaluate('''el=>{const b=el.getBoundingClientRect();return {bottom:b.bottom,height:innerHeight,clipped:[...el.querySelectorAll('button,input,select,textarea')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&(r.right>b.right+1||r.left<b.left-1||r.bottom>b.bottom+1)}).map(e=>e.outerHTML.slice(0,100))}}''')
                    assert not bounds['clipped'],bounds
                    assert bounds['bottom']<=bounds['height']+1,bounds
                    page.screenshot(path=str(out/f'{scope}-{width}x{height}.png'))
                page.set_viewport_size({'width':1280,'height':900})
                page.once('dialog',lambda dialog:dialog.accept())
                view.locator('[data-ie-undo-shots]').click()
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(0)

                # 已有一整段设置时，先展示结果，原要求/绑定不提前改变。
                view.locator('[data-ie-add]').click();view.locator('[data-ie-end]').fill('6')
                view.locator('.ie-prompt-label .reference-editor').fill('按图片要求修改本镜头，保留我的设置')
                view.locator('[data-ie-reference]').first.check()
                before=view.locator('.ie-list [data-ie-select]').first.get_attribute('data-ie-select')
                detect.click();expect(view.locator('.ie-shot-dialog')).to_be_visible(timeout=20000)
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(1)
                view.locator('[data-shot-apply=preserve]').click()
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(3)
                assert view.locator('.ie-list [data-ie-select]').first.get_attribute('data-ie-select')==before
                for row in range(3):
                    view.locator('.ie-list [data-ie-select]').nth(row).click()
                    expect(view.locator('[data-ie-instruction]')).to_have_value('按图片要求修改本镜头，保留我的设置')
                    expect(view.locator('[data-ie-reference]').first).to_be_checked()
                page.screenshot(path=str(out/f'{scope}-preserved.png'))
                # 刷新后重新导入同一文件，区间和撤销仍从该源片草稿恢复。
                page.reload();select_source(source)
                expect(view.locator('.ie-subtitle')).to_contain_text('6.00 秒')
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(3)
                view.locator('[data-ie-undo-shots]').click()
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(1)
                expect(view.locator('[data-ie-instruction]')).to_have_value('按图片要求修改本镜头，保留我的设置')

                # 不可用解码器不改草稿；取消与换源也不能让迟到结果覆盖当前源片。
                detect.evaluate('el=>{window.__shotDecoder=window.VideoDecoder;window.VideoDecoder=undefined;}')
                detect.click();expect(view.locator('.ie-status')).to_contain_text('不支持视频解码')
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(1)
                detect.evaluate('el=>{window.VideoDecoder=window.__shotDecoder;}')
                select_source(long_source);expect(view.locator('.ie-subtitle')).to_contain_text('90.00 秒')
                detect.click();expect(detect).to_have_text('取消探测');detect.click()
                expect(view.locator('.ie-status')).to_contain_text('已取消镜头探测')
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(0)
                detect.click();expect(detect).to_have_text('取消探测');select_source(source)
                expect(view.locator('.ie-subtitle')).to_contain_text('6.00 秒')
                expect(detect).to_have_text('自动探测镜头')
                expect(view.locator('.ie-list [data-ie-select]')).to_have_count(1)
                assert not errors,errors
                assert not writes,writes
                evidence.append({'scope':scope,'cuts':[0,2,4,6],'existing_settings_preserved':True,'undo_restored':True,'cancel_and_source_change':True,'writes':writes,'page_errors':errors})
                page.close()
            browser.close()
        (out/'verification.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:server.shutdown()
