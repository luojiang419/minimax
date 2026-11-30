"""桌面及云端共享页 Ctrl 加减选与批量删除；全部使用隔离作品。"""
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest
from playwright.sync_api import expect, BrowserType
from tests.test_works_media_browser import install as install_desktop
from tests.test_shared_browser_workbench import install as install_browser

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/works-ctrl-delete363'
BROWSER_CHANNEL = 'msedge'
HEADLESS = True


@pytest.fixture(autouse=True)
def browser_for_ctrl_interaction(monkeypatch):
    launch = BrowserType.launch
    def chromium_launch(self, *args, **kwargs):
        kwargs['channel'] = BROWSER_CHANNEL
        kwargs['headless'] = HEADLESS
        return launch(self, *args, **kwargs)
    monkeypatch.setattr(BrowserType, 'launch', chromium_launch)


def setup(studio, mode, width=1280):
    approve = {'value': True}
    if mode == 'browser':
        page, _, data, errors, dialogs = install_browser(studio, accept_dialog=lambda _: approve['value'])
        items = data['items']
        page.locator('.dock [data-target="works"]').click()
    else:
        page, _, items, _, errors = install_desktop(studio)
        dialogs = []
        def confirm(dialog):
            dialogs.append(dialog.message)
            dialog.accept() if approve['value'] else dialog.dismiss()
        page.on('dialog', confirm)
    page.set_viewport_size({'width': width, 'height': 1000})
    expect(page.locator('.work-card')).to_have_count(24)
    deleted, failures = [], set()
    def remove(route):
        if route.request.method != 'DELETE':
            return route.fallback()
        value = unquote(urlparse(route.request.url).path.rsplit('/', 1)[1])
        work = next(row for row in items if row['id'] == value or 'file:' + row['filename'] == value)
        deleted.append(work['id'])
        if work['id'] in failures:
            return route.fulfill(status=409, json={'detail': '测试作品被占用'})
        items[:] = [row for row in items if row['id'] != work['id']]
        route.fulfill(json={'ok': True, 'deleted': True})
    page.route('**/api/works/*', remove)
    page.route('**/api/image-studio/images/*', remove)
    return page, items, errors, dialogs, approve, deleted, failures


@pytest.mark.parametrize('mode', ['desktop', 'browser'])
@pytest.mark.parametrize('width', [1280, 600])
def test_ctrl_toggles_selection_and_deletes_only_selected(studio, mode, width):
    page, _, errors, dialogs, _, deleted, _ = setup(studio, mode, width)
    cards = page.locator('.work-card')
    ids = [cards.nth(index).get_attribute('data-work-id') for index in range(3)]
    cards.first.locator('.work-image').click()
    expect(cards.first).to_have_class('work-card selected')
    for index in [0, 2, 0, 1]:
        cards.nth(index).locator('.work-image').click(modifiers=['Control'])
    expect(page.locator('.works-selection-count')).to_have_text('已选择 2 个作品')
    expect(page.locator('.work-select:checked')).to_have_count(2)
    assert page.locator('.player-modal.open').count() == 0
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'{mode}-{width}-selected.png'), animations='disabled')
    page.get_by_role('button', name='删除所选', exact=True).click()
    expect(page.locator('.works-batch-progress')).to_have_text('已删除 2 个作品')
    expect(page.locator('.works-selection-count')).to_have_text('已选择 0 个作品')
    expect(page.locator('.works-delete-selected')).to_be_disabled()
    assert set(deleted) == {ids[1], ids[2]}
    assert len(dialogs) == 1 and '2 个作品' in dialogs[0]
    expect(page.locator(f'.work-card[data-work-id="{ids[0]}"]')).to_be_visible()
    for id in ids[1:]:
        expect(page.locator(f'.work-card[data-work-id="{id}"]')).to_have_count(0)
    assert not errors, errors


@pytest.mark.parametrize('mode', ['desktop', 'browser'])
def test_cancel_and_failed_deletion_keep_selection(studio, mode):
    page, _, errors, dialogs, approve, deleted, failures = setup(studio, mode)
    cards = page.locator('.work-card')
    ids = [cards.nth(index).get_attribute('data-work-id') for index in range(3)]
    for index in [0, 1]:
        cards.nth(index).locator('.work-image').click(modifiers=['Control'])
    approve['value'] = False
    page.locator('.works-delete-selected').click()
    assert not deleted
    expect(page.locator('.works-selection-count')).to_have_text('已选择 2 个作品')
    failures.add(ids[1]);approve['value'] = True
    page.locator('.works-delete-selected').click()
    expect(page.locator('.works-batch-progress')).to_contain_text('已删除 1 个作品，失败 1 个')
    expect(page.locator('.works-batch-progress')).to_contain_text('测试作品被占用')
    expect(page.locator('.works-selection-count')).to_have_text('已选择 1 个作品')
    expect(page.locator(f'.work-card[data-work-id="{ids[0]}"]')).to_have_count(0)
    expect(page.locator(f'.work-card[data-work-id="{ids[1]}"] .work-select')).to_be_checked()
    expect(page.locator(f'.work-card[data-work-id="{ids[2]}"]')).to_be_visible()
    assert len(dialogs) == 2 and len(deleted) == 2
    assert not errors, errors


@pytest.mark.parametrize('mode', ['desktop', 'browser'])
def test_ctrl_selection_crosses_pages(studio, mode):
    page, _, errors, _, _, deleted, _ = setup(studio, mode)
    first = page.locator('.work-card').first
    id = first.get_attribute('data-work-id')
    first.locator('.work-image').click(modifiers=['Control'])
    page.locator('[data-works-page="next"]').click()
    expect(page.locator('.works-page-info')).to_contain_text('第 2 /')
    page.locator('.work-card').first.locator('.work-image').click(modifiers=['Control'])
    expect(page.locator('.works-selection-count')).to_have_text('已选择 2 个作品')
    page.locator('.works-delete-selected').click()
    expect(page.locator('.works-selection-count')).to_have_text('已选择 0 个作品')
    assert len(deleted) == 2 and id in deleted
    assert not errors, errors
