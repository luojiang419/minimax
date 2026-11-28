"""已升级页面的显存默认方案和Ref2VA/纯文本模式切换。"""
from pathlib import Path
import re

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


@pytest.mark.parametrize('source', ['web', 'desktop'])
@pytest.mark.parametrize('vram', [8, 12, 16])
def test_standard_video_remains_selectable_under_hardware_recommendation(studio, source, vram):
    from urllib.parse import urlsplit

    page, _, data, errors, _ = install(studio)
    if source == 'desktop':
        def desktop_asset(route):
            name = urlsplit(route.request.url).path.split('/assets/studio/', 1)[1]
            file = Path(__file__).resolve().parents[1]/'desktop-workbench/src'/name
            if file.is_file():
                route.fulfill(body=file.read_bytes(), content_type='text/css' if file.suffix == '.css' else 'text/javascript')
            else:
                route.fallback()
        page.route('**/assets/studio/**', desktop_asset)
    policy = {'automatic': True, 'vram_gb': vram, 'base_steps': 12, 'version': 2,
              'effective_mode': 'sage_attention',
              'reference_workflow': 'h3-ref-turbo4-flow' if vram < 16 else '__legacy__'}
    data['settings'].update(acceleration_mode='sage_attention', default_steps=12)
    choices = {'defaults': {'视频': ''}, 'hardware_acceleration': policy, 'workflows': [
        {'id': 'h3-default', 'name': '标准视频生成（H3）', 'type': '视频', 'steps': 12, 'ready': True, 'supported': True},
        {'id': 'h3-ref-turbo4-flow', 'name': '多参考视频 · 四步快速预览', 'type': '视频',
         'route': 'REF2VA', 'steps': 4, 'ready': True, 'supported': True}]}
    page.route('**/api/workflows', lambda r:r.fulfill(json=choices))
    page.route('**/api/config', lambda r:r.fulfill(json={'resolutions': [SPEC],
        'defaults': {'resolution': SPEC, 'duration': 2, 'steps': 12},
        'acceleration_mode': 'sage_attention', 'hardware_acceleration': policy}))
    page.reload()
    expect(page.locator('.video-workflow-select option[value="h3-default"]')).to_have_count(1)
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.creation-head [data-work-mode="references"]').click()
    trigger = page.get_by_role('button', name='视频生成工作流', exact=True)
    expect(trigger).to_contain_text('四步快速预览' if vram < 16 else '标准视频生成')
    trigger.click()
    menu = page.get_by_role('dialog', name='选择视频生成工作流', exact=True)
    # 默认已是标准时只显示一个入口；低显存推荐四步时保留独立标准入口。
    standard = menu.locator(f'[data-workflow-value="{"__legacy__" if vram < 16 else ""}"] .workflow-picker-choice')
    expect(standard).to_be_enabled()
    standard.click()
    expect(trigger).to_contain_text('标准视频生成')
    expect(page.locator('.steps-input')).to_have_value('12')
    for mode in ('keyframes', 'references'):
        page.locator(f'.creation-head [data-work-mode="{mode}"]').click()
        expect(trigger).to_contain_text('标准视频生成')
    with page.expect_response(lambda r:r.url.endswith('/api/workflows')):
        page.evaluate("window.dispatchEvent(new Event('workflow-center-changed'))")
    expect(trigger).to_contain_text('标准视频生成')
    page.locator('.prompt-editor-wrap .reference-editor').fill('A paper boat floats on a blue lake.')
    with page.expect_response(lambda r:r.url.endswith('/api/generate-upload') and r.request.method == 'POST'):
        page.locator('.generate').click()
    field = re.search(r'name="workflow_id"\r?\n\r?\n([^\r\n]*)', data['submitted'][-1])
    assert field and field.group(1) == ('__legacy__' if vram < 16 else '')
    steps = re.search(r'name="steps"\r?\n\r?\n([^\r\n]*)', data['submitted'][-1])
    assert steps and steps.group(1) == '12'
    assert not errors, errors
