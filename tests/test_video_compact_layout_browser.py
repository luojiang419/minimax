"""视频素材模式标题栏、进阶单排参数与控件状态的真实浏览器验收。"""
import json
import threading
from http.server import ThreadingHTTPServer

from tests.test_image_studio_viewer_browser import expect, sync_playwright
from scripts.segment_workbench_preview import PreviewHandler, ROOT


def test_video_header_and_single_row_parameters_resize_without_losing_values():
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    out=ROOT/'outputs/video-compact-controls';out.mkdir(parents=True,exist_ok=True)
    evidence=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1920,'height':1080})
            page.emulate_media(reduced_motion='reduce')
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            expect(page.locator('.ie-parameters-dock .steps-input')).to_be_visible()
            steps=page.locator('.steps-input').element_handle()
            page.locator('.steps-input').fill('16')
            mode=page.locator('.editor-mode-slot [data-ie-scope=video]')
            for width,height in ((1920,1080),(1440,900),(1280,820),(960,768),(872,894),(390,844)):
                page.set_viewport_size({'width':width,'height':height})
                page.evaluate('()=>document.fonts.ready')
                page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
                geometry=page.evaluate('''()=>{
                  const rect=e=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height}};
                  const header=document.querySelector('.creation-head'),row=document.querySelector('.ie-bottom:has(.ie-parameters-dock)');
                  const controls=[...row.querySelectorAll('.canvas-parameter input,.canvas-parameter select,:scope>button,:scope>label>select')].filter(el=>el.getClientRects().length);
                  const panelStyle=getComputedStyle(row),innerStyle=getComputedStyle(row.querySelector('.canvas-controls'));
                  return {header:rect(header),modes:[...header.querySelectorAll('button')].map(rect),row:rect(row),
                    panelBorder:panelStyle.borderTopWidth,innerBorder:innerStyle.borderTopWidth,
                    controls:controls.map(rect),overflow:row.scrollWidth>row.clientWidth+1,
                    font:parseFloat(getComputedStyle(document.querySelector('.steps-input')).fontSize),
                    outputFont:parseFloat(getComputedStyle(row.querySelector(':scope>label')).fontSize),
                    pageOverflow:document.documentElement.scrollWidth>innerWidth};
                }''')
                evidence.append({'viewport':[width,height],**geometry})
                (out/'layouts.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
                assert len(geometry['controls'])==8,geometry
                assert geometry['panelBorder']=='1px' and geometry['innerBorder']=='0px',geometry
                assert not geometry['overflow'] and not geometry['pageOverflow'],geometry
                for button in geometry['modes']:
                    assert button['left']>=geometry['header']['left'] and button['right']<=geometry['header']['right']+1,geometry
                assert max(b['top'] for b in geometry['modes'])<min(b['bottom'] for b in geometry['modes']),geometry
                for control in geometry['controls']:
                    assert control['left']>=geometry['row']['left'] and control['right']<=geometry['row']['right']+1,geometry
                if width>700:
                    assert geometry['header']['height']<=44,geometry
                    assert geometry['font']==geometry['outputFont'],geometry
                    assert max(c['bottom'] for c in geometry['controls'])-min(c['bottom'] for c in geometry['controls'])<=1,geometry
                    assert max(c['top'] for c in geometry['controls'])<min(c['bottom'] for c in geometry['controls']),geometry
                    assert geometry['controls'][1]['width']>=65,geometry
                page.screenshot(path=str(out/f'advanced-{width}-{height}.png'),full_page=width<=700)
                expect(page.locator('.steps-input')).to_have_value('16')
            page.set_viewport_size({'width':1280,'height':820})
            mode.locator('[data-ie-mode=single]').click()
            expect(page.locator('.canvas>.canvas-controls')).to_be_visible()
            expect(page.locator('.creation-head [data-work-mode]')).to_have_count(2)
            page.locator('.creation-head [data-work-mode=keyframes]').click()
            expect(page.locator('[data-work-mode=keyframes]')).to_have_class('active')
            page.locator('.creation-head [data-work-mode=references]').click()
            expect(page.locator('[data-work-mode=references]')).to_have_class('active')
            mode.locator('[data-ie-mode=segments]').click()
            expect(page.locator('.ie-bottom .steps-input')).to_have_value('16')
            assert steps.evaluate('el=>el===document.querySelector(".steps-input")')
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()
