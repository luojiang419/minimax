"""图片预览与全屏的左键、中键平移及中断恢复，不调用 GPU。"""
import pytest

from tests.test_image_studio_viewer_browser import OUT, expect, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('embedded', [False, True])
@pytest.mark.parametrize('button', ['left', 'middle'])
def test_preview_drag_pans_with_capture_without_opening_fullscreen(studio, embedded, button):
    page, frame, _data, errors = open_page(studio, embedded)
    stage = frame.locator('#previewStage')
    stage.hover()
    page.mouse.wheel(0, -500)
    expect(frame.locator('#previewScale')).not_to_have_text('100%')
    frame.wait_for_timeout(200)
    box = stage.bounding_box()
    x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    scroll = frame.evaluate('[scrollX, scrollY]')
    transform = "el=>{const m=new DOMMatrix(getComputedStyle(el).transform);return {x:m.m41,y:m.m42,scale:m.a}}"
    before = frame.locator('#preview').evaluate(transform)
    page.mouse.move(x, y)
    page.mouse.down(button=button)
    expect(stage).to_have_class('preview-stage is-zoomed is-dragging')
    assert stage.evaluate('el=>getComputedStyle(el).cursor') == 'grabbing'
    page.mouse.move(x + 80, y + 55, steps=5)
    moved = frame.locator('#preview').evaluate(transform)
    assert moved['x'] > before['x'] + 50
    assert moved['y'] > before['y'] + 30
    assert abs(moved['scale'] - before['scale']) < .01
    # 拖出预览区域仍捕获指针，到边界停止，松键后不再跟随鼠标。
    page.mouse.move(box['x'] - 12, y, steps=5)
    outside = frame.locator('#preview').evaluate(transform)
    assert outside['x'] < moved['x']
    assert stage.evaluate('el=>el.classList.contains("is-dragging")')
    page.mouse.up(button=button)
    assert not stage.evaluate('el=>el.classList.contains("is-dragging")')
    page.mouse.move(x, y)
    frame.wait_for_timeout(180)
    stopped = frame.locator('#preview').evaluate(transform)
    assert abs(stopped['x'] - outside['x']) < 1
    assert not frame.locator('#imageDialog').evaluate('el=>el.open')
    # 放大状态点按不误开全屏，中键也不会引起自动滚屏。
    page.mouse.click(x, y, button=button)
    assert not frame.locator('#imageDialog').evaluate('el=>el.open')
    assert frame.evaluate('[scrollX, scrollY]') == scroll
    page.screenshot(path=str(OUT / f'preview-pan-{button}-{embedded}.png'))
    frame.locator('#previewReset').click()
    expect(frame.locator('#previewScale')).to_have_text('100%')
    frame.locator('#zoom').click()
    expect(frame.locator('#imageDialog')).to_be_visible()
    # 全屏复用同一平移逻辑。
    frame.wait_for_timeout(300)
    frame.locator('#viewerStage').hover()
    page.mouse.wheel(0, -500)
    frame.wait_for_timeout(200)
    full = frame.locator('#viewerStage').bounding_box()
    x, y = full['x'] + full['width'] / 2, full['y'] + full['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down(button=button)
    page.mouse.move(x + 75, y + 50, steps=5)
    assert frame.locator('#largeImage').evaluate(transform)['x'] > 40
    page.mouse.up(button=button)
    assert not frame.locator('#viewerStage').evaluate('el=>el.classList.contains("is-dragging")')
    assert not errors, errors


def test_pan_interruption_cleans_up_and_next_drag_recovers(studio):
    page, frame, _data, errors = open_page(studio)
    stage = frame.locator('#previewStage')
    stage.hover()
    page.mouse.wheel(0, -500)
    frame.wait_for_timeout(200)
    box = stage.bounding_box()
    x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    stage.evaluate('el=>el.addEventListener("pointerdown",event=>el.dataset.testPointerId=event.pointerId)')
    for stop in ('capture', 'blur', 'reset'):
        page.mouse.move(x, y)
        page.mouse.down(button='middle')
        page.mouse.move(x + 35, y + 25, steps=3)
        assert stage.evaluate('el=>el.classList.contains("is-dragging")')
        if stop == 'capture':
            stage.evaluate('el=>el.releasePointerCapture(Number(el.dataset.testPointerId))')
        elif stop == 'blur':
            frame.evaluate('window.dispatchEvent(new Event("blur"))')
        else:
            frame.locator('#previewReset').evaluate('el=>el.click()')
        # 无须等待鼠标松键，失焦/捕获丢失/重置本身就要结束平移。
        if stop == 'capture':
            page.mouse.move(x + 36, y + 26)
        assert not stage.evaluate('el=>el.classList.contains("is-dragging")')
        page.mouse.up(button='middle')
        before = frame.locator('#preview').evaluate('el=>el.style.transform')
        page.mouse.move(x - 60, y - 35)
        assert frame.locator('#preview').evaluate('el=>el.style.transform') == before
    expect(frame.locator('#previewScale')).to_have_text('100%')
    page.mouse.click(x, y, button='middle')
    assert not frame.locator('#imageDialog').evaluate('el=>el.open')
    stage.click()
    expect(frame.locator('#imageDialog')).to_be_visible()
    assert not errors, errors
