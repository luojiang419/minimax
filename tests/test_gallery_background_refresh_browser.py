"""后台新作品到达时，保留用户当前操作的卡片、缩略图和分页状态。"""
import pytest
from playwright.sync_api import expect

from tests.test_works_media_browser import install as install_desktop
from tests.test_shared_browser_workbench import install as install_browser

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('entry', ['desktop', 'browser'])
def test_background_insert_preserves_gallery(studio, entry):
    if entry == 'desktop':
        page, _, items, _, errors = install_desktop(studio)
    else:
        page, _, data, errors, _ = install_browser(studio)
        items = data['items']
        page.locator('.dock [data-target="works"]').click()
    cards = page.locator('.work-card')
    expect(cards).to_have_count(24)
    cards.nth(2).focus()
    page.evaluate("""() => {
        window.oldCard = document.activeElement;
        window.oldMedia = oldCard.querySelector('.work-image').firstChild;
        window.loadingChanges = [];
        new MutationObserver(() => loadingChanges.push(document.querySelector('.refresh-works').disabled))
            .observe(document.querySelector('.refresh-works'), {attributes:true, attributeFilter:['disabled']});
    }""")
    items.insert(0, dict(items[0], id='new-work', created_at=500, filename='new-work.mp4'))
    expect(cards.first).to_have_attribute('data-work-id', 'new-work', timeout=18000)
    assert page.evaluate("""oldCard === document.activeElement &&
        oldCard.querySelector('.work-image').firstChild === oldMedia && !loadingChanges.includes(true)""")
    assert not errors
