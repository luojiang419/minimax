"""正式页面的步数编辑、原工作流保存及按真实阶段显示高级参数。"""
from pathlib import Path
import shutil

import pytest

from app.external_models import atomic_json
from tests.test_workflow_center import center as center, import_all, weight
from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/workflow-controls-validation'


@pytest.fixture
def sampling_center(center, monkeypatch):
    monkeypatch.setattr('app.adult_video_access.unlocked', lambda: True)
    instance = import_all(center)
    root = Path(__file__).resolve().parents[1]
    shutil.copytree(root/'app/workflow_resources', instance.root/'app/workflow_resources', dirs_exist_ok=True)
    monkeypatch.setattr('app.workflow_runtime.available', lambda *_: True)
    monkeypatch.setattr('app.workflow_runtime.profile', lambda *_: {'custom_nodes': str(instance.root/'nodes')})
    catalog = instance.catalog()
    catalog['presets'][0]['recipe'] = 'krea'
    upscale = weight(instance.root/'upscale', 'ClearReality.pth')
    catalog['resources'].append({'id': 'extra-0-4x-clearrealityv1', 'family': 'Krea2',
        'category': '放大模型', 'category_dir': 'upscale_models', 'filename': upscale.name, 'name': 'ClearReality'})
    instance.change(lambda d: d['resources'].__setitem__('extra-0-4x-clearrealityv1', {'path': str(upscale)}))
    fields = {}
    for role, category in [('main', '视频主模型'), ('encoder', '文本编码器'), ('vae', 'VAE'), ('audio', '音频 VAE')]:
        name = {'main': 'minimax_h3_fl2va.safetensors', 'encoder': 'minimax_h3_text.safetensors',
                'vae': 'minimax_h3_video_vae.safetensors', 'audio': 'minimax_h3_audio_vae.safetensors'}[role]
        path = weight(instance.root/'video', name)
        id = 'h3-' + role
        fields[role] = id
        catalog['resources'].append({'id': id, 'family': 'H3', 'category': category,
            'category_dir': 'diffusion_models', 'name': name, 'filename': name})
        instance.change(lambda d, id=id, path=path: d['resources'].__setitem__(id, {'path': str(path)}))
    for id in ('h3-default', 'mystic-fl-flow'):
        catalog['presets'].append({'id': id, 'name': id, 'family': 'H3', 'type': '视频', 'builtin': True,
            'supported': True, 'steps': 20, 'cfg': 1, 'route': 'FL2VA', 'loras': [], **fields})
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    instance.command({'action': 'default', 'kind': '图片', 'id': 'preset'})
    instance.command({'action': 'default', 'kind': '视频', 'id': 'mystic-fl-flow'})
    return instance


def connect(studio, instance):
    page, base, data, errors, dialogs = install(studio)
    def command(route):
        try:
            route.fulfill(json=instance.command(route.request.post_data_json['request']))
        except ValueError as error:
            route.fulfill(status=422, json={'detail': str(error)})
    page.route('**/api/workbench/command/workflow_center', command)
    page.route('**/api/workflows', lambda r: r.fulfill(json=instance.choices()))
    page.route('**/api/image-studio/workflows', lambda r: r.fulfill(json=instance.choices()))
    page.reload()
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".video-workflow-select").options.length > 2')
    OUT.mkdir(parents=True, exist_ok=True)
    return page, base, data, errors, dialogs


def editor(page):
    page.locator('.dock [data-target="settings"]').click()
    page.locator('.settings-nav-group summary').click()
    page.locator('[data-setting="model-composer"]').click()
    pane = page.locator('[data-setting-pane="model-composer"]')
    expect(pane.get_by_label('工作流采样步数')).to_be_visible()
    return pane


def test_video_picker_hides_locked_workflow_and_old_default(studio, sampling_center, monkeypatch):
    monkeypatch.setattr('app.adult_video_access.unlocked', lambda: False)
    page, _, data, errors, _ = connect(studio, sampling_center)
    page.locator('.dock [data-target="workbench"]').click()
    select = page.locator('.video-workflow-select')
    expect(select.locator('option[value="mystic-fl-flow"]')).to_have_count(0)
    expect(select.locator('option[value=""]')).to_have_text('默认：标准视频生成（H3）')
    page.locator('.dock [data-target="settings"]').click()
    page.locator('.settings-search').fill('NSFW')
    expect(page.locator('.settings-search-results')).to_have_text('没有找到设置项')
    monkeypatch.setattr('app.adult_video_access.unlocked', lambda: True)
    page.reload()
    page.locator('.dock [data-target="workbench"]').click()
    expect(select.locator('option[value="mystic-fl-flow"]')).to_have_count(1)
    assert not errors, errors


def test_editor_updates_existing_workflow_and_shows_actual_stages(studio, sampling_center):
    page, _, _, errors, _ = connect(studio, sampling_center)
    pane = editor(page)
    pane.get_by_label('工作流采样步数').fill('16')
    pane.locator('.wc-advanced summary').click()
    pane.get_by_label('二次采样步数', exact=True).fill('10')
    pane.get_by_label('分块放大步数', exact=True).fill('7')
    pane.get_by_label('分块放大降噪强度', exact=True).fill('0.35')
    pane.get_by_role('button', name='保存修改', exact=True).click()
    expect(pane.locator('.wc-status')).to_contain_text('修改已保存')
    snapshot = sampling_center.resolve('preset', '图片')
    assert snapshot['steps'] == 16
    assert snapshot['settings']['advanced']['secondary']['steps'] == 10
    assert snapshot['settings']['advanced']['upscale'] == {'steps': 7, 'denoise': .35}
    page.screenshot(path=str(OUT/'multi-stage-settings.png'))
    page.reload()
    pane = editor(page)
    expect(pane.get_by_label('工作流采样步数')).to_have_value('16')
    expect(pane.get_by_label('二次采样步数', exact=True)).to_have_value('10')
    pane.get_by_label('基础工作流').select_option('h3-default')
    expect(pane.locator('.wc-advanced')).to_have_count(0)
    pane.get_by_label('基础工作流').select_option('mystic-fl-flow')
    pane.locator('.wc-advanced summary').click()
    expect(pane.get_by_label('主采样调度器')).to_be_visible()
    expect(pane.get_by_label('二次采样步数', exact=True)).to_have_count(0)
    pane.get_by_label('工作流采样步数').fill('24')
    pane.get_by_label('主采样采样器').select_option('euler')
    pane.get_by_label('主采样调度器').select_option('beta')
    pane.get_by_role('button', name='保存修改', exact=True).click()
    expect(pane.locator('.wc-status')).to_contain_text('修改已保存')
    assert sampling_center.resolve('mystic-fl-flow', '视频')['settings']['advanced']['main']['scheduler'] == 'beta'
    page.set_viewport_size({'width': 390, 'height': 844})
    pane.locator('.wc-advanced').scroll_into_view_if_needed()
    page.screenshot(path=str(OUT/'video-settings-390.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not errors, errors


def test_creation_steps_remain_editable_across_refresh_and_reach_submission(studio, sampling_center):
    page, _, data, errors, _ = connect(studio, sampling_center)
    page.locator('.dock [data-target="workbench"]').click()
    steps = page.locator('.steps-input')
    expect(steps).to_be_enabled()
    steps.fill('28')
    page.evaluate('window.dispatchEvent(new Event("workflow-center-changed"))')
    expect(steps).to_have_value('28')
    page.locator('.prompt-editor-wrap .reference-editor').fill('一只小猫在海边散步')
    page.locator('.generate').click()
    expect(page.locator('.task-card[data-job-id="browser-job"]')).to_be_visible()
    assert any('28' in body and 'mystic-fl-flow' in body for body in data['submitted'])
    page.locator('.dock [data-target="image"]').click()
    frame = page.frame_locator('.image-studio-frame')
    image_steps = frame.locator('#steps')
    expect(image_steps).to_be_enabled()
    expect(image_steps).to_have_value('8')
    image_steps.fill('18')
    page.evaluate('document.querySelector(".image-studio-frame").contentWindow.postMessage({type:"workflow-center-changed"},"*")')
    expect(image_steps).to_have_value('18')
    frame.locator('#prompt-editor').fill('一间森林里的小屋')
    with page.expect_response(lambda response: response.url.endswith('/api/image-studio/jobs')
                              and response.request.method == 'POST'):
        frame.locator('#generate').click()
    assert studio[2]['submitted'][-1]['steps'] == 18
    assert studio[2]['submitted'][-1]['workflow_id'] == 'preset'
    page.screenshot(path=str(OUT/'editable-image-steps.png'))
    assert not errors, errors
