"""画面缩放/平移后控制条固定，并继续播放、跳转、调音和还原。"""
from pathlib import Path
import json
import re

import pytest
from playwright.sync_api import expect

from tests.test_background_submission_browser import page as controls_page
from tests.test_editor_mode_generation_browser import prepare_creation_page

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('mode',['single','segments'])
@pytest.mark.parametrize('size',[(1280,820),(1920,1080),(2560,1440)])
def test_zoom_keeps_progress_controls_fixed_and_interactive(controls_page,mode,size):
    page,base,errors=controls_page
    page.set_viewport_size({'width':size[0],'height':size[1]})
    runtime=(ROOT/'desktop-workbench/src/demo-runtime.js').read_text(encoding='utf-8')
    runtime+='\nwindow.__qaControls={playTaskInPreview};window.__queue=submissionQueue;window.__runtime=runtime;'
    page.route('**/demo-runtime.js*',lambda route:route.fulfill(body=runtime,content_type='text/javascript'))
    def video_response(route):
        data=(ROOT/'tests/fixtures/mock-upstream-video.mp4').read_bytes()
        match=re.fullmatch(r'bytes=(\d+)-(\d*)',route.request.headers.get('range',''))
        if match:
            start=int(match[1]);end=min(int(match[2]) if match[2] else len(data)-1,len(data)-1)
            route.fulfill(status=206,body=data[start:end+1],content_type='video/mp4',headers={'Accept-Ranges':'bytes','Content-Range':f'bytes {start}-{end}/{len(data)}'})
        else:route.fulfill(body=data,content_type='video/mp4',headers={'Accept-Ranges':'bytes'})
    page.route('**/preview-controls-test.mp4',video_response)
    prepare_creation_page(page,base)
    page.locator(f'.editor-mode-slot [data-ie-scope=video] [data-ie-mode={mode}]').click()
    page.evaluate('url=>window.__qaControls.playTaskInPreview({id:"controls-test",status:"done",output:url})',base+'/preview-controls-test.mp4')
    media=page.locator('.preview-media');controls=page.locator('.preview-video-controls');progress=controls.locator('.preview-playback-progress')
    page.wait_for_function('document.querySelector(".preview-media").readyState>=2')
    expect(controls).to_be_visible()
    assert media.evaluate('el=>el.controls') is False
    # 最大化时通用 input 最小高度不能让进度条溢出网格、覆盖播放按钮。
    play=controls.locator('[data-preview-play]')
    for y in (4,14,24):
        assert play.evaluate('''(el,y)=>{
          const rect=el.getBoundingClientRect();
          return el.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+y));
        }''',y),f'{size}: play button covered at y={y}'
    if not media.evaluate('el=>el.paused'):media.evaluate('el=>el.pause()')
    for y in (4,14,24):
        media.evaluate('el=>{el.currentTime=0;}')
        play.click(position={'x':14,'y':y})
        page.wait_for_function('!document.querySelector(".preview-media").paused')
        play.click(position={'x':14,'y':y})
        page.wait_for_function('document.querySelector(".preview-media").paused')
    if not media.evaluate('el=>el.paused'):controls.locator('[data-preview-play]').click()
    before=progress.bounding_box();bar=controls.bounding_box();viewport=page.locator('.preview').bounding_box()
    page.mouse.move(viewport['x']+viewport['width']/2,viewport['y']+viewport['height']*.35)
    for _ in range(3):page.mouse.wheel(0,-200)
    page.wait_for_function('document.querySelector(".preview").classList.contains("is-zoomed")')
    page.mouse.down(button='middle');page.mouse.move(viewport['x']+viewport['width']*.6,viewport['y']+viewport['height']*.4);page.mouse.up(button='middle')
    after=progress.bounding_box()
    assert all(abs(before[k]-after[k])<=1 for k in ('x','y','width','height')),(before,after)
    assert all(abs(bar[k]-controls.bounding_box()[k])<=1 for k in ('x','y','width','height'))
    assert 'scale(' in media.get_attribute('style')
    evidence=ROOT/'outputs/preview-controls300';evidence.mkdir(parents=True,exist_ok=True)
    page.locator('.preview').screenshot(path=str(evidence/f'zoom-fixed-{mode}-{size[0]}.png'))
    (evidence/f'zoom-fixed-{mode}-{size[0]}.json').write_text(json.dumps({'progress_before':before,'progress_after':after,'controls_before':bar,'controls_after':controls.bounding_box(),'transform':media.evaluate('el=>el.style.transform')},indent=2),encoding='utf-8')
    duration=media.evaluate('el=>el.duration')
    progress.click(position={'x':after['width']/2,'y':after['height']/2})
    page.wait_for_function('!document.querySelector(".preview-media").seeking')
    assert abs(media.evaluate('el=>el.currentTime')-duration/2)<=duration*.15
    progress.press('Home')
    controls.locator('[data-preview-play]').press('Space')
    page.wait_for_function('!document.querySelector(".preview-media").paused')
    controls.locator('[data-preview-play]').click()
    page.wait_for_function('document.querySelector(".preview-media").paused')
    controls.locator('[data-preview-mute]').click();assert media.evaluate('el=>el.muted')
    controls.locator('.preview-playback-volume').press('End');assert media.evaluate('el=>el.volume')==1 and not media.evaluate('el=>el.muted')
    controls.locator('[data-preview-reset]').click();assert media.evaluate('el=>el.style.transform')==''
    controls.locator('[data-preview-fullscreen]').click()
    page.wait_for_function('document.fullscreenElement===document.querySelector(".preview")')
    controls.locator('[data-preview-fullscreen]').click()
    page.wait_for_function('!document.fullscreenElement')
    assert not errors,errors
