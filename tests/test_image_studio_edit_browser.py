"""图片继续编辑恢复原任务，隔离 API 验证回填、再次提交及异步保护。"""
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/image-edit-validation'


def original(studio, references=True):
    page, base, data, _ = studio
    data['images'][0]['job_id'] = 'original-job'
    return {
        'id': 'original-job', 'prompt': '把参考图中的猫放到窗边，保留原来的围巾',
        'size': '768x1344', 'steps': 12, 'seed': 0, 'total': 2,
        'reference_count': 2 if references else 0,
        'references': [{'name': '原图二.png', 'url': '/test-image/b.png'},
                       {'name': '原图三.png', 'url': '/test-image/c.png'}] if references else [],
    }


@pytest.mark.parametrize('embedded', [False, True])
@pytest.mark.parametrize('references', [False, True])
def test_continue_edit_restores_original_inputs_and_resubmits(studio, embedded, references):
    snapshot = original(studio, references)
    studio[0].route('**/api/image-studio/jobs/original-job', lambda route: route.fulfill(json=snapshot))
    page, frame, data, errors = open_page(studio, embedded)
    frame.locator('#prompt-editor').fill('当前未提交草稿')
    raw = page.request.get(studio[1] + '/test-image/a.png').body()
    frame.locator('#references').set_input_files({'name': '当前图.png', 'mimeType': 'image/png', 'buffer': raw})
    expect(frame.locator('#referenceCount')).to_have_text('1 / 20')
    frame.locator('#useReference').click()
    expect(frame.locator('#prompt')).to_have_value(snapshot['prompt'])
    for key, value in [('size', '768x1344'), ('steps', '12'), ('seed', '0'), ('count', '2')]:
        expect(frame.locator('#' + key)).to_have_value(value)
    expect(frame.locator('#referenceList .ref')).to_have_count(2 if references else 0)
    if references:
        assert frame.locator('#referenceList .ref').evaluate_all('els=>els.map(el=>el.title)') == ['原图二.png', '原图三.png']
    restored = frame.locator('#referenceList .ref img').evaluate_all('els=>els.map(el=>el.src)')
    assert all(url.startswith('data:image/png;base64,') for url in restored)
    assert data['submitted'] == []
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'restored-{embedded}-{references}.png'))
    frame.locator('#prompt-editor').fill(snapshot['prompt'] + '，改成夜景')
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][0] == {'workflow_id':'__legacy__','model':'qwen-image-2.1','optimize_prompt':True,'prompt': snapshot['prompt'] + '，改成夜景', 'size': '768x1344',
                                    'steps': 12, 'n': 2, 'seed': 0, 'image': restored}
    assert not errors, errors


def test_late_restore_and_missing_reference_preserve_new_input(studio):
    snapshot = original(studio)
    held = []
    studio[0].route('**/api/image-studio/jobs/original-job', lambda route: held.append(route))
    page, frame, data, errors = open_page(studio)
    frame.locator('#prompt-editor').fill('等待回填之前的内容')
    frame.locator('#useReference').click()
    expect(frame.locator('#generate')).to_be_disabled()
    frame.locator('#prompt-editor').fill('用户刚输入的新需求')
    assert len(held) == 1
    held.pop().fulfill(json=snapshot)
    expect(frame.locator('#notice')).to_contain_text('未覆盖当前输入')
    expect(frame.locator('#prompt')).to_have_value('用户刚输入的新需求')
    expect(frame.locator('#referenceList .ref')).to_have_count(0)
    expect(frame.locator('#generate')).to_be_enabled()
    page.route('**/test-image/b.png', lambda route: route.fulfill(status=404))
    frame.locator('#useReference').click()
    assert len(held) == 1
    held.pop().fulfill(json=snapshot)
    expect(frame.locator('#notice')).to_contain_text('原参考图 1 读取失败')
    expect(frame.locator('#prompt')).to_have_value('用户刚输入的新需求')
    expect(frame.locator('#generate')).to_be_enabled()
    assert not data['submitted'] and not errors, errors


def test_legacy_job_without_saved_references_restores_available_fields(studio):
    snapshot = original(studio)
    del snapshot['references']
    snapshot.update(total=3, seed=None)
    studio[0].route('**/api/image-studio/jobs/original-job', lambda route: route.fulfill(json=snapshot))
    _, frame, _, errors = open_page(studio)
    frame.locator('#useReference').click()
    expect(frame.locator('#prompt')).to_have_value(snapshot['prompt'])
    expect(frame.locator('#notice')).to_contain_text('旧任务未保存原参考图，请重新添加')
    expect(frame.locator('#referenceList .ref')).to_have_count(0)
    expect(frame.locator('#count')).to_have_value('3')
    expect(frame.locator('#seed')).to_have_value('')
    assert not errors, errors


def test_transparent_setting_is_sent_saved_and_restored_from_api_work(studio):
    snapshot = original(studio, references=False)
    snapshot['transparent'] = True
    studio[0].route('**/api/image-studio/jobs/original-job', lambda route: route.fulfill(json=snapshot))
    page, frame, data, errors = open_page(studio)
    checkbox = frame.get_by_role('checkbox', name='透明背景')
    expect(checkbox).not_to_be_checked()
    checkbox.check()
    frame.locator('#prompt-editor').fill('透明 PNG 图片')
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][0]['transparent'] is True
    page.reload()
    expect(page.get_by_role('checkbox', name='透明背景')).to_be_checked()
    page.get_by_role('checkbox', name='透明背景').uncheck()
    page.locator('#gallery [data-image-id="a"]').click()
    page.locator('#useReference').click()
    expect(page.get_by_role('checkbox', name='透明背景')).to_be_checked()
    page.locator('#clearInput').click()
    expect(page.get_by_role('checkbox', name='透明背景')).to_be_checked()
    assert not errors, errors


def test_twenty_api_references_restore_without_exceeding_displayed_limit(studio):
    snapshot = original(studio)
    snapshot['references'] = [{'name': f'参考图 {index + 1}.png', 'url': '/test-image/b.png'} for index in range(20)]
    snapshot['reference_count'] = 20
    studio[0].route('**/api/image-studio/jobs/original-job', lambda route: route.fulfill(json=snapshot))
    _, frame, _, errors = open_page(studio)
    frame.locator('#useReference').click()
    expect(frame.locator('#referenceCount')).to_have_text('20 / 20')
    expect(frame.locator('#referenceList .ref')).to_have_count(20)
    expect(frame.locator('#referenceList .ref-add')).to_have_count(0)
    frame.locator('#referenceList .ref button[aria-label]').first.click()
    expect(frame.locator('#referenceCount')).to_have_text('19 / 20')
    expect(frame.locator('#referenceList .ref-add')).to_have_count(1)
    assert not errors, errors
