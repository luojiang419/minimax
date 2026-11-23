"""任务较多时，真实滚轮应滚动任务栏，且折叠后重新展开仍可用。"""
from pathlib import Path

import pytest

from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/video-task-scroll'


@pytest.mark.parametrize('width,height', [(1280, 820), (1920, 1080), (960, 640)])
def test_video_task_wheel_scrolls_to_last_card_and_back(studio, width, height):
    page, _, data, errors, _ = install(studio)
    page.set_viewport_size({'width': width, 'height': height})
    data['jobs'] = [dict(id=f'scroll-{index:03}', status='queued', mode='references',
                         resolution='0.6MP 9:16 - 608x1056', duration=15, steps=12,
                         created_at=1000-index) for index in range(100)]
    page.locator('.dock [data-target="workbench"]').click()
    expect(page.locator('.task-card')).to_have_count(100)
    body = page.locator('#videoTaskBody')
    # 分段编辑器会在任务栏后追加节点，不能再依赖任务栏是最后一个子元素。
    assert page.locator('.workbench > .rail:last-child').count() == 0
    assert body.evaluate('el => el.scrollHeight > el.clientHeight')
    for reopened in (False, True):
        if reopened:
            page.locator('.task-rail-toggle').click()
            expect(page.locator('.task-rail-toggle')).to_have_attribute('aria-expanded', 'false')
            page.locator('.task-rail-toggle').click()
            expect(page.locator('.task-rail-toggle')).to_have_attribute('aria-expanded', 'true')
        box = body.bounding_box()
        page.mouse.move(box['x'] + box['width']/2, box['y'] + min(150, box['height']/2))
        page.mouse.wheel(0, 500)
        page.wait_for_function("document.querySelector('#videoTaskBody').scrollTop>0")
        page.mouse.wheel(0, 20000)
        page.wait_for_function('''() => {
          const el=document.querySelector('#videoTaskBody');
          return el.scrollTop>0 && Math.abs(el.scrollHeight-el.clientHeight-el.scrollTop)<2;
        }''')
        last = page.locator('.task-card').last.bounding_box()
        assert last['y']+last['height'] <= box['y']+box['height']+1
        page.mouse.wheel(0, -20000)
        expect(body).to_have_js_property('scrollTop', 0)
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'{width}-{height}.png'))
    assert not errors, errors
