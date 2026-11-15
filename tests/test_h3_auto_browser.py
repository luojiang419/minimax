"""已升级页面的显存默认方案和Ref2VA/纯文本模式切换。"""
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect
from tests.test_shared_browser_workbench import install, SPEC

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1]/'outputs/auto282-ui'


@pytest.mark.parametrize(('vram', 'manual_vsa'), [(8, False), (12, False), (16, False), (8, True)])
def test_hardware_default_switches_without_using_reference_lora_for_text(studio, vram, manual_vsa):
    page, _, data, errors, _ = install(studio)
    policy = {'automatic': not manual_vsa, 'vram_gb': vram, 'base_steps': 12,
              'version': 1, 'retired_vsa_default': True,
              'reference_workflow': 'h3-ref-turbo4-flow' if vram <= 12 else '__legacy__',
              'effective_mode': 'vsa_4step' if manual_vsa else 'sage_attention'}
    data['settings'].update(acceleration_mode=policy['effective_mode'], default_steps=4, workbench_reference_model='ref2va')
    choices = {'defaults': {'视频': 'old-default'}, 'hardware_acceleration': policy, 'workflows': [
        {'id': 'h3-ref-turbo4-flow', 'name': 'Ref2VA · 四步快速预览', 'type': '视频', 'family': 'H3',
         'route': 'REF2VA', 'steps': 4, 'ready': True, 'supported': True}]}
    page.route('**/api/workflows', lambda r:r.fulfill(json=choices))
    page.route('**/api/workbench/command/workflow_center', lambda r:r.fulfill(json=policy))
    page.route('**/api/config', lambda r:r.fulfill(json={'resolutions':[SPEC], 'defaults':{'resolution':SPEC,'duration':2,'steps':12},
        'acceleration_mode':policy['effective_mode'], 'hardware_acceleration':policy}))
    page.reload()
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length===1')
    selector=page.locator('.video-workflow-select')
    expect(selector.locator('option')).to_have_count(3)
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.creation-head [data-work-mode="references"]').click()
    steps=page.locator('.steps-input')
    expect(steps).to_have_value('4' if manual_vsa or vram <= 12 else '12')
    expect(selector.locator('option').first).to_contain_text('多参考' if vram <= 12 and not manual_vsa else '标准视频生成')
    assert 'SageAttention' not in selector.inner_text() and 'VSA' not in selector.inner_text()
    page.locator('.creation-head [data-work-mode="keyframes"]').click()
    expect(steps).to_have_value('4' if manual_vsa else '12')
    expect(selector.locator('option').first).to_contain_text('标准视频生成')
    expect(page.locator('.video-prompt-technique')).to_have_count(0)
    OUT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(OUT/f'{vram}gb-{manual_vsa}.png'))
    if manual_vsa:
        page.locator('.prompt-editor-wrap .reference-editor').fill('A paper boat floats on a blue lake.')
        with page.expect_response(lambda r:r.url.endswith('/api/generate-upload') and r.request.method=='POST'):
            page.locator('.generate').click()
        assert '__legacy__' in data['submitted'][-1]
    assert not errors,errors
