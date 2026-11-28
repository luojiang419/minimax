"""独立/内嵌页面确认框、取消反馈、批量删除和迟到轮询。"""
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect, image, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/image-cancel-delete-validation'


@pytest.mark.parametrize('embedded', [False, True])
def test_task_cross_requires_confirmation_and_waits_for_backend(studio, embedded):
    page, _, data, errors = studio
    data['jobs'] = [{'id': 'active', 'status': 'running', 'prompt': '测试生成', 'images': [], 'completed': 1, 'total': 4}]
    calls, dialogs = [], []
    accept = [False]
    def dialog(value):
        dialogs.append(value.message)
        value.accept() if accept[0] else value.dismiss()
    page.on('dialog', dialog)
    def cancel(route):
        calls.append(route.request.method)
        data['jobs'][0].update(cancel_requested=True, message='正在停止')
        route.fulfill(json=data['jobs'][0])
    page.route('**/api/image-studio/jobs/active/cancel', cancel)
    page, frame, _, _ = open_page(studio, embedded)
    cross = frame.locator('[data-job-id="active"] .task-remove')
    expect(cross).to_be_visible()
    cross.click()
    assert not calls and len(dialogs) == 1
    accept[0] = True
    cross.click()
    expect(frame.locator('[data-job-id="active"] strong')).to_have_text('取消中')
    expect(cross).to_be_disabled()
    assert calls == ['POST']
    # 只有服务端确认退出，前端才展示已取消。
    data['jobs'][0].update(status='canceled', phase='canceled', message='图片生成已取消')
    frame.locator('#refresh').click()
    expect(frame.locator('[data-job-id="active"] strong')).to_have_text('已取消')
    page.route('**/api/image-studio/jobs/active', lambda route: (calls.append(route.request.method), data['jobs'].clear(), route.fulfill(json={'deleted': True})))
    accept[0] = False
    cross.click()
    assert calls == ['POST']
    accept[0] = True
    cross.click()
    expect(frame.locator('[data-job-id="active"]')).to_have_count(0)
    assert calls == ['POST', 'DELETE']
    assert any('删除' in text for text in dialogs)
    assert not errors, errors


@pytest.mark.parametrize('embedded', [False, True])
def test_delete_multiple_images_confirmation_partial_failure_and_reload(studio, embedded):
    page, frame, data, errors = open_page(studio, embedded)
    button = frame.locator('#deleteSelected')
    assert button.evaluate("el=>Boolean(el.compareDocumentPosition(document.getElementById('download')) & Node.DOCUMENT_POSITION_FOLLOWING)")
    frame.locator('[data-image-id="a"]').click()
    frame.locator('[data-image-id="b"]').click(modifiers=['Control'])
    expect(button).to_have_text('删除选中 (2)')
    calls, accept = [], [False]
    page.on('dialog', lambda dialog: dialog.accept() if accept[0] else dialog.dismiss())
    def delete(route):
        item_id = route.request.url.rsplit('/', 1)[1]
        calls.append(item_id)
        if item_id == 'b':
            route.fulfill(status=503, json={'detail': '暂时无法删除'})
        else:
            data['images'][:] = [item for item in data['images'] if item['id'] != item_id]
            route.fulfill(json={'deleted': True})
    page.route('**/api/image-studio/images/*', delete)
    button.click()
    assert not calls
    accept[0] = True
    button.click()
    expect(frame.locator('#notice')).to_contain_text('已删除 1 张图片；1 张删除失败')
    expect(frame.locator('[data-image-id="a"]')).to_have_count(0)
    expect(frame.locator('[data-image-id="b"]')).to_have_attribute('aria-pressed', 'true')
    expect(frame.locator('#selectionCount')).to_have_text('已选 1 张')
    page.reload()
    frame = page.frames[1] if embedded else page.main_frame
    expect(frame.locator('#gallery [data-image-id]')).to_have_count(2)
    expect(frame.locator('[data-image-id="a"]')).to_have_count(0)
    assert sorted(calls) == ['a', 'b'] and not errors, errors


def test_deleting_all_more_than_nine_images_rejects_stale_poll_and_clears_preview(studio):
    page, base, data, errors = studio
    data['images'] = [image(str(i), 100-i) for i in range(12)]
    page, frame, _, _ = open_page(studio)
    frame.locator('[data-image-id="0"]').click()
    frame.locator('[data-image-id="11"]').click(modifiers=['Shift'])
    expect(frame.locator('#selectionCount')).to_have_text('已选 12 张')
    expect(frame.locator('#useVideo')).to_be_disabled()
    data['hold'] = True
    frame.locator('#refresh').click()
    page.wait_for_timeout(100)
    assert data['held']
    stale = list(data['images'])
    page.on('dialog', lambda dialog: dialog.accept())
    def delete(route):
        assert route.request.method == 'DELETE'
        data['images'][:] = [item for item in data['images'] if item['id'] != route.request.url.rsplit('/', 1)[1]]
        route.fulfill(json={'deleted': True})
    page.route('**/api/image-studio/images/*', delete)
    frame.locator('#deleteSelected').click()
    expect(frame.locator('#gallery [data-image-id]')).to_have_count(0)
    expect(frame.locator('#preview')).to_be_hidden()
    expect(frame.locator('#download')).to_be_disabled()
    expect(frame.locator('#deleteSelected')).to_be_disabled()
    for route in data['held']:
        route.fulfill(json={'jobs': [{'id': 'late', 'status': 'completed', 'images': stale}]})
    data['held'].clear()
    data['hold'] = False
    page.wait_for_timeout(100)
    expect(frame.locator('#gallery [data-image-id]')).to_have_count(0)
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT/'deleted-all.png'))
    assert not errors, errors


def test_progress_cancel_failure_keeps_task_and_all_controls_usable(studio):
    page, _, data, errors = studio
    data['jobs'] = [{'id': 'active', 'status': 'running', 'prompt': '测试', 'images': [], 'completed': 0, 'total': 4}]
    page, frame, _, _ = open_page(studio)
    page.on('dialog', lambda dialog: dialog.accept())
    page.route('**/api/image-studio/jobs/active/cancel', lambda route: route.fulfill(status=503, json={'detail': '停止未确认'}))
    frame.locator('[data-job-id="active"]').click()
    frame.locator('#cancelGeneration').click()
    expect(frame.locator('#notice')).to_contain_text('取消失败：停止未确认')
    expect(frame.locator('#cancelGeneration')).to_be_enabled()
    expect(frame.locator('[data-job-id="active"]')).to_have_count(1)
    frame.locator('#closeProgress').click()
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT/'task-cancel.png'))
    assert not errors, errors


@pytest.mark.parametrize('embedded', [False, True], ids=['web', 'desktop'])
def test_deleting_last_output_removes_recent_task_without_empty_placeholder(studio, embedded):
    import copy
    page, _, data, errors = studio
    data['jobs'] = [
        {'id': 'done', 'status': 'completed', 'images': data['images'][:2], 'completed': 2, 'total': 2},
        {'id': 'other', 'status': 'completed', 'images': data['images'][2:], 'completed': 1, 'total': 1},
        {'id': 'active', 'status': 'running', 'images': [], 'completed': 0, 'total': 2},
        {'id': 'failed', 'status': 'failed', 'images': [], 'completed': 0, 'total': 1},
    ]
    page, frame, _, _ = open_page(studio, embedded)
    page.on('dialog', lambda dialog: dialog.accept())
    fail_second = [True]

    def delete(route):
        identifier = route.request.url.rsplit('/', 1)[1]
        if identifier == 'b' and fail_second[0]:
            route.fulfill(status=503, json={'detail': '测试删除失败'})
            return
        data['images'] = [item for item in data['images'] if item['id'] != identifier]
        for job in data['jobs']:
            job['images'] = [item for item in job['images'] if item['id'] != identifier]
        data['jobs'] = [job for job in data['jobs'] if job['status'] != 'completed' or job['images']]
        route.fulfill(json={'deleted': True})

    page.route('**/api/image-studio/images/*', delete)
    frame.locator('[data-image-id="a"]').click()
    frame.locator('[data-image-id="b"]').click(modifiers=['Control'])
    frame.locator('#deleteSelected').click()
    expect(frame.locator('#notice')).to_contain_text('1 张删除失败')
    expect(frame.locator('#jobCount')).to_have_text('4')
    expect(frame.locator('[data-job-id="done"]')).to_have_count(0)
    # 删除最后一张时，删除前发出的轮询不能复活任务或原图。
    data['hold'] = True
    frame.locator('#refresh').click()
    page.wait_for_timeout(100)
    assert data['held']
    stale = copy.deepcopy(data['jobs'])
    fail_second[0] = False
    frame.locator('#deleteSelected').click()
    expect(frame.locator('#jobCount')).to_have_text('3')
    expect(frame.locator('[data-job-id="done"]')).to_have_count(0)
    expect(frame.locator('[data-image-id="b"]')).to_have_count(0)
    for route in data['held']:
        route.fulfill(json={'jobs': stale})
    data['held'].clear()
    data['hold'] = False
    page.wait_for_timeout(100)
    expect(frame.locator('#jobCount')).to_have_text('3')
    expect(frame.locator('[data-job-id="active"]')).to_have_count(1)
    expect(frame.locator('[data-job-id="failed"]')).to_have_count(1)
    page.reload()
    frame = page.frames[1] if embedded else page.main_frame
    expect(frame.locator('#jobCount')).to_have_text('3')
    expect(frame.locator('[data-job-id="done"]')).to_have_count(0)
    expect(frame.locator('[data-image-id="c"]')).to_have_count(1)
    assert not errors, errors
