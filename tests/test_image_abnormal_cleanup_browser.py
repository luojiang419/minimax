"""独立及内嵌图片页清理按钮、准备队列持久化和迟到轮询验收。"""
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/image-cleanup-validation'


def job(job_id, status):
    return {'id': job_id, 'status': status, 'prompt': job_id, 'images': [], 'total': 1, 'completed': 0}


@pytest.mark.parametrize('embedded', [False, True])
def test_clear_abnormal_preserves_images_and_active_jobs_after_reload(studio, embedded):
    page, _, data, errors = studio
    data['jobs'] = [job('failed', 'failed'), job('empty', 'completed'), job('running', 'running'), job('queued', 'queued')]
    calls = []

    def cleanup(route):
        calls.append(route.request.method)
        data['jobs'] = [item for item in data['jobs'] if item['id'] not in {'failed', 'empty'}]
        route.fulfill(json={'removed_ids': ['failed', 'empty'], 'removed_count': 2})

    page.route('**/api/image-studio/jobs/clear-abnormal', cleanup)
    page, frame, _, _ = open_page(studio, embedded)
    button = frame.get_by_role('button', name='清理异常', exact=True)
    expect(button).to_be_enabled()
    assert button.evaluate("el=>Boolean(el.compareDocumentPosition(document.getElementById('useReference')) & Node.DOCUMENT_POSITION_FOLLOWING)")
    frame.locator('#gallery [data-job-id="failed"]').click()
    expect(frame.locator('#progress')).to_be_visible()
    # 真实浏览器队列产生准备失败任务，并由 IndexedDB 保存。
    page.route('**/api/image-studio/jobs', lambda route: route.fulfill(status=503, json={'detail': '隔离提交失败'})
               if route.request.method == 'POST' else route.fallback())
    frame.locator('#closeProgress').click()
    frame.locator('#prompt-editor').fill('准备失败的任务')
    frame.locator('#generate').click()
    expect(frame.locator('#gallery .gallery-task.error')).to_have_count(1)
    frame.locator('#closeProgress').click()
    frame.locator('#gallery [data-job-id="failed"]').click()
    # 点击进度浮层底下的按钮，模拟用户先收起异常详情。
    frame.locator('#closeProgress').click()
    button.click()
    expect(frame.locator('#notice')).to_have_text('已清理 3 个异常任务')
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(2)
    expect(frame.locator('#gallery [data-image-id]')).to_have_count(3)
    expect(frame.locator('#jobCount')).to_have_text('2')
    expect(frame.locator('#progress')).to_be_hidden()
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'cleaned-{embedded}.png'))
    page.reload()
    frame = page.frames[1] if embedded else page.main_frame
    expect(frame.locator('#jobCount')).to_have_text('2')
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(2)
    expect(frame.locator('#gallery [data-image-id]')).to_have_count(3)
    button = frame.get_by_role('button', name='清理异常', exact=True)
    page.route('**/api/image-studio/jobs/clear-abnormal', lambda route: route.fulfill(json={'removed_ids': [], 'removed_count': 0}))
    button.click()
    expect(frame.locator('#notice')).to_have_text('没有需要清理的异常任务')
    assert calls == ['POST'] and not errors, errors


def test_late_poll_cannot_restore_cleaned_jobs_and_failure_keeps_records(studio):
    page, _, data, errors = studio
    data['jobs'] = [job('failed', 'failed')]
    page, frame, _, _ = open_page(studio)
    button = frame.locator('#clearAbnormal')
    held = []
    page.route('**/api/image-studio/jobs/clear-abnormal', lambda route: held.append(route))
    data['hold'] = True
    frame.locator('#refresh').click()
    page.wait_for_timeout(100)
    assert data['held']
    stale = list(data['jobs'])
    button.click()
    expect(button).to_be_disabled()
    assert len(held) == 1
    data['jobs'] = []
    held.pop().fulfill(json={'removed_ids': ['failed'], 'removed_count': 1})
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(0)
    for route in data['held']:
        route.fulfill(json={'jobs': stale})
    data['held'].clear()
    data['hold'] = False
    page.wait_for_timeout(100)
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(0)
    data['jobs'] = [job('other-failed', 'failed')]
    frame.locator('#refresh').click()
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(1)
    button.click()
    assert len(held) == 1
    held.pop().fulfill(status=503, json={'detail': '服务暂时不可用'})
    expect(frame.locator('#notice')).to_contain_text('部分清理失败：服务暂时不可用')
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(1)
    expect(button).to_be_enabled()
    assert not errors, errors


def test_cleanup_is_available_without_any_images(studio):
    page, base, data, errors = studio
    data['images'] = []
    data['jobs'] = [job('failed', 'failed')]
    page.route('**/api/image-studio/jobs/clear-abnormal', lambda route: route.fulfill(json={'removed_ids': ['failed'], 'removed_count': 1}))
    page.goto(base + '/image-studio/')
    expect(page.locator('#jobCount')).to_have_text('1')
    expect(page.locator('#useReference')).to_be_disabled()
    page.locator('#clearAbnormal').click()
    expect(page.locator('#jobCount')).to_have_text('0')
    expect(page.locator('#notice')).to_have_text('已清理 1 个异常任务')
    assert not errors, errors
