"""教程使用真实同次生成的阶段图，验证滑动、放大和阶段切换。"""
import json
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect
from tests.test_workflow_picker_browser import catalog

pytest_plugins=('tests.test_image_studio_viewer_browser',)
ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('desktop',[False,True],ids=['web','desktop'])
@pytest.mark.parametrize('workflow_id',['krea-simple','krea-v5'])
def test_real_stage_images_can_be_compared_without_selecting_workflow(studio,desktop,workflow_id):
    page,base,_,errors=studio
    page.emulate_media(reduced_motion='reduce')
    page.route('**/api/image-studio/workflows',lambda r:r.fulfill(json={'defaults':{'图片':'qwen-default'},'workflows':catalog('图片')}))
    page.goto(base+('/desktop/image-studio/index.html' if desktop else '/image-studio/'))
    page.locator(f'#imageWorkflow option[value="{workflow_id}"]').wait_for(state='attached')
    before=page.locator('#imageWorkflow').input_value()
    page.get_by_role('button',name='图片生成工作流',exact=True).click()
    page.locator(f'.workflow-picker-menu [data-workflow-value="{workflow_id}"] .workflow-help-button').click()
    dialog=page.locator('.workflow-guide-dialog')
    compare=dialog.locator('.workflow-stage-comparison')
    expect(compare).to_contain_text('同图阶段对比 · 本机实测')
    canvas=compare.locator('.workflow-compare-canvas');canvas.scroll_into_view_if_needed()
    page.wait_for_function("[...document.querySelectorAll('.workflow-compare-canvas img')].every(img=>img.complete&&img.naturalWidth>0)")
    range=compare.get_by_role('slider',name='拖动查看处理前后对比')
    range.focus();page.keyboard.press('Home')
    expect(range).to_have_value('0')
    assert '100%' in compare.locator('.workflow-compare-before').evaluate('el=>el.style.clipPath')
    page.keyboard.press('End');expect(range).to_have_value('100')
    canvas.scroll_into_view_if_needed()
    box=canvas.bounding_box()
    page.mouse.move(box['x']+box['width']*.5,box['y']+box['height']*.5)
    page.mouse.down();page.mouse.move(box['x']+box['width']*.25,box['y']+box['height']*.5);page.mouse.up()
    assert 23<=int(range.input_value())<=27
    compare.get_by_role('button',name='查看局部细节',exact=True).click()
    expect(canvas).to_have_class('workflow-compare-canvas is-zoomed')
    compare.get_by_role('button',name='二次细化 → 分块放大',exact=True).click()
    expect(range).to_have_value('50')
    expect(compare.locator('.workflow-compare-label.is-before')).to_have_text('二次细化')
    expect(compare.locator('.workflow-compare-label.is-after')).to_have_text('分块放大')
    assert compare.locator('.workflow-compare-canvas>img').get_attribute('src').endswith('stage-3.webp')
    expect(compare.locator('.workflow-compare-originals a')).to_have_count(3)
    for link in compare.locator('.workflow-compare-originals a').all():
        assert page.request.get(link.get_attribute('href')).ok
    compare.locator('summary').click()
    expect(compare.locator('.workflow-compare-details')).to_contain_text('2026111501')
    assert page.locator('#imageWorkflow').input_value()==before
    compare.get_by_role('button',name='查看完整画面',exact=True).click()
    compare.get_by_role('button',name='初次生成 → 二次细化',exact=True).click()
    canvas.scroll_into_view_if_needed()
    page.wait_for_function("[...document.querySelectorAll('.workflow-compare-canvas img')].every(img=>img.complete&&img.naturalWidth>0)")
    out=ROOT/'.tmp/workflow-picker-validation';out.mkdir(parents=True,exist_ok=True)
    canvas.screenshot(path=str(out/f'{workflow_id}-comparison-{"desktop" if desktop else "web"}.png'))
    page.set_viewport_size({'width':390,'height':844})
    canvas.scroll_into_view_if_needed()
    assert compare.evaluate('el=>el.scrollWidth<=el.clientWidth')
    assert dialog.evaluate('el=>el.scrollWidth<=el.clientWidth')
    page.screenshot(path=str(out/f'{workflow_id}-comparison-mobile-{"desktop" if desktop else "web"}.png'))
    dialog.get_by_role('button',name='关闭使用教程',exact=True).click()
    expect(dialog).to_have_count(0)
    assert not errors,errors
