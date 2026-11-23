"""缩略图多选在鼠标按下后释放修饰键、轮询和键盘操作时保持一致。"""
import pytest

from tests.test_image_studio_viewer_browser import expect, image, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('embedded', [False, True])
def test_control_selection_uses_modifiers_at_mouse_press(studio, embedded):
    page, frame, data, errors = open_page(studio, embedded)
    first = frame.locator('#gallery [data-image-id="a"]')
    second = frame.locator('#gallery [data-image-id="b"]')
    first.click()
    second.hover()
    page.keyboard.down('Control')
    page.mouse.down()
    page.keyboard.up('Control')
    # 轮询可以在按下和释放鼠标之间重绑 onclick。
    with page.expect_response(lambda response: response.url.endswith('/api/image-studio/jobs')):
        frame.locator('#refresh').evaluate('button=>button.click()')
    page.mouse.up()
    expect(frame.locator('#selectionCount')).to_have_text('已选 2 张')
    expect(first).to_have_attribute('aria-pressed', 'true')
    expect(second).to_have_attribute('aria-pressed', 'true')
    expect(frame.locator('#useVideo')).to_have_text('添加 2 张到视频参考')
    second.click(modifiers=['Control'])
    expect(frame.locator('#selectionCount')).to_have_text('已选 1 张')
    expect(second).to_have_attribute('aria-pressed', 'false')
    assert not data['submitted'] and not errors, errors


@pytest.mark.parametrize('embedded', [False, True])
def test_control_toggle_shift_range_keyboard_and_limit(studio, embedded):
    page, _, data, errors = studio
    data['images'] = [image(str(index), 100-index) for index in range(10)]
    page.goto(studio[1] + ('/parent' if embedded else '/image-studio/'))
    frame = page.frames[1] if embedded else page.main_frame
    cards = frame.locator('#gallery [data-image-id]')
    expect(cards).to_have_count(10)
    cards.nth(0).click()
    page.keyboard.down('Control')
    try:
        for index in range(1, 9):
            cards.nth(index).click()
        expect(frame.locator('#selectionCount')).to_have_text('已选 9 张')
        cards.nth(9).click()
        expect(frame.locator('#selectionCount')).to_have_text('已选 10 张')
        expect(frame.locator('#useVideo')).to_be_disabled()
        expect(frame.locator('#deleteSelected')).to_be_enabled()
    finally:
        page.keyboard.up('Control')
    frame.locator('#refresh').click()
    expect(frame.locator('#gallery [aria-pressed="true"]')).to_have_count(10)
    cards.nth(2).click()
    expect(frame.locator('#selectionCount')).to_have_text('已选 1 张')
    cards.nth(5).click(modifiers=['Shift'])
    expect(frame.locator('#selectionCount')).to_have_text('已选 4 张')
    cards.nth(1).focus()
    cards.nth(1).press('Enter')
    expect(frame.locator('#selectionCount')).to_have_text('已选 1 张')
    expect(cards.nth(1)).to_have_attribute('aria-pressed', 'true')
    assert not data['submitted'] and not errors, errors
