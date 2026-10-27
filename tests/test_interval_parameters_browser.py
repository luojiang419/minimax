"""真实共享页面验证参数迁移、简洁回迁及两页刻度边界，不提交生成。"""
import json
import subprocess
import threading
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect, sync_playwright
from scripts.segment_workbench_preview import PreviewHandler, ROOT


def test_interval_parameters_and_ruler_layout(tmp_path):
    source=tmp_path/'short.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=blue:size=160x90:rate=24',
                    '-frames:v','100','-c:v','libx264','-pix_fmt','yuv420p',str(source)],check=True,capture_output=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    out=ROOT/'outputs/interval-layout';out.mkdir(parents=True,exist_ok=True);evidence=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            for scope in ('video','clone'):
                page=browser.new_page(viewport={'width':1440,'height':900},device_scale_factor=1.25)
                errors=[];writes=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:writes.append(r.url) if r.method not in ('GET','HEAD') else None)
                page.goto(f'http://127.0.0.1:{server.server_port}/'+('?page=clone' if scope=='clone' else ''))
                view=page.frame_locator('.clone-center-frame') if scope=='clone' else page
                expect(view.locator('[data-ie-detect-shots]')).to_be_visible()
                if scope=='clone':view.locator('[data-mixed-files]').set_input_files(source)
                else:
                    parameters=page.locator('.canvas-controls').element_handle()
                    steps=page.locator('.steps-input').element_handle()
                    page.locator('.steps-input').fill('16')
                    with page.expect_file_chooser() as chooser:page.locator('.ie-side-tabs .asset-preview').first.click()
                    chooser.value.set_files(source)
                    expect(page.locator('.ie-overview .ie-parameters-dock .canvas-controls')).to_be_visible()
                    assert parameters.evaluate('el=>el===document.querySelector(".canvas-controls")')
                    mode=page.locator('.editor-mode-slot [data-ie-scope=video]')
                    mode.locator('[data-ie-mode=single]').click()
                    expect(page.locator('.canvas>.canvas-controls')).to_be_visible()
                    expect(page.locator('.steps-input')).to_have_value('16')
                    mode.locator('[data-ie-mode=segments]').click()
                    expect(page.locator('.ie-parameters-dock .steps-input')).to_have_value('16')
                    assert steps.evaluate('el=>el===document.querySelector(".steps-input")')
                expect(view.locator('.ie-subtitle')).to_contain_text('4.17 秒')
                for width,height in ((1440,900),(1280,720),(872,894)):
                    page.set_viewport_size({'width':width,'height':height})
                    view.locator('[data-ie-zoom-fit]').click()
                    page.evaluate('()=>document.fonts.ready')
                    page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
                    geometry=view.locator('.ie-overview').evaluate('''el=>{
                        const rect=e=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height}};
                        const labels=[...el.querySelectorAll('.ie-tick-label')].map(rect);
                        return {overview:rect(el),ruler:rect(el.querySelector('.ie-ticks')),viewport:rect(el.querySelector('.ie-timeline-scroll')),
                            track:rect(el.querySelector('.ie-track')),labels,
                            parameters:[...el.querySelectorAll('.canvas-parameter')].map(rect),
                            controls:el.querySelector('.canvas-controls')?rect(el.querySelector('.canvas-controls')):null,
                            editorBottom:el.closest('.interval-editor').getBoundingClientRect().bottom,windowHeight:innerHeight};}''')
                    assert geometry['editorBottom']<=geometry['windowHeight']+1,geometry
                    assert geometry['ruler']['height']>=24 and geometry['ruler']['bottom']<=geometry['track']['top'],geometry
                    assert len(geometry['labels'])>=3
                    for label in geometry['labels']:
                        assert label['top']>=geometry['ruler']['top'] and label['bottom']<=geometry['ruler']['bottom'],geometry
                        assert label['left']>=geometry['viewport']['left']-1 and label['right']<=geometry['viewport']['right']+1,geometry
                    for left,right in zip(geometry['labels'],geometry['labels'][1:]):
                        assert left['right']+1<=right['left'],geometry
                    if scope=='video':
                        assert len(geometry['parameters'])==4
                        for field in geometry['parameters']:
                            assert field['left']>=geometry['overview']['left'] and field['right']<=geometry['overview']['right']+1,geometry
                            assert field['top']>=geometry['track']['bottom'] and field['bottom']<=geometry['controls']['bottom'],geometry
                    view.locator('[data-ie-zoom-in]').click()
                    view.locator('.ie-timeline-scroll').evaluate('el=>el.scrollLeft=el.scrollWidth')
                    page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
                    end=view.locator('.ie-timeline-scroll').evaluate('''el=>{const r=el.getBoundingClientRect();return [...el.querySelectorAll('.ie-tick-label')].map(x=>{const b=x.getBoundingClientRect();return {inside:b.left>=r.left-1&&b.right<=r.right+1,text:x.textContent}})}''')
                    assert end and all(item['inside'] for item in end),end
                    view.locator('[data-ie-zoom-fit]').click()
                    page.screenshot(path=str(out/f'{scope}-{width}x{height}.png'))
                    evidence.append({'scope':scope,'viewport':[width,height],'geometry':geometry,'zoomed_end_labels':end})
                assert not errors and not writes,{'errors':errors,'writes':writes}
                page.close()
            browser.close()
        (out/'verification.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:server.shutdown()
