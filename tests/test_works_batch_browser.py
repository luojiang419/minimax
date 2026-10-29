"""真实工作台多选、跨页、Shift 滑选、批量模式及下载交互。"""
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from tests.test_works_media_browser import install
from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/works-batch249'


def test_selection_across_pages_shift_hover_and_batch_modes(studio):
    page, _, _, _, errors = install(studio)
    calls = []
    batch = {'batch_id': 'batch-249', 'status': 'done', 'total': 2, 'running': 0, 'done': 1, 'skipped': 1, 'failed': 0, 'items': []}

    def api(route):
        if route.request.method == 'POST':
            calls.append(route.request.post_data_json)
        route.fulfill(json=batch)
    page.route('**/api/upscale-batches**', api)
    page.locator('[data-works-type="video"]').click()
    expect(page.locator('.work-card')).to_have_count(24)
    page.locator('.works-multiselect').click()
    page.locator('.work-card .work-select').nth(0).check()
    expect(page.locator('.works-selection-count')).to_have_text('已选择 1 个视频')
    first, last = page.locator('.work-card').nth(0).bounding_box(), page.locator('.work-card').nth(2).bounding_box()
    page.mouse.move(last['x'] + last['width'] + 4, last['y'] + last['height'] + 4)
    page.keyboard.down('Shift')
    page.mouse.move(first['x'] + 2, first['y'] - 4)
    page.keyboard.up('Shift')
    expect(page.locator('.works-selection-count')).to_have_text('已选择 3 个视频')
    page.locator('[data-works-page="next"]').click()
    expect(page.locator('.works-page-info')).to_contain_text('第 2 /')
    page.locator('.work-card .work-select').nth(0).check()
    expect(page.locator('.works-selection-count')).to_have_text('已选择 4 个视频')
    page.locator('[data-works-page="previous"]').click()
    expect(page.locator('.works-page-info')).to_contain_text('第 1 /')
    expect(page.locator('.work-select:checked')).to_have_count(3)
    page.locator('.works-upscale-selected').click()
    expect(page.locator('.works-batch-progress')).to_contain_text('已完成 1')
    assert len(calls[0]['filenames']) == 4 and calls[0]['mode'] == 'skip'
    page.locator('.works-upscale-all').click()
    expect(page.locator('.works-upscale-dialog')).to_be_visible()
    expect(page.locator('input[name="upscale-mode"][value="skip"]')).to_be_checked()
    page.locator('input[name="upscale-mode"][value="all"]').check()
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / 'all-upscale-dialog.png'))
    with page.expect_response('**/api/upscale-batches'):
        page.locator('.works-upscale-dialog button[value="confirm"]').click()
    page.wait_for_function("document.querySelector('.works-batch-progress').textContent.includes('已完成 1')")
    assert calls[-1] == {'query': '', 'media_type': 'video', 'mode': 'all'}
    page.locator('.works-search').fill('clip-1')
    expect(page.locator('.works-selection-count')).to_have_text('已选择 0 个视频')
    assert not errors, errors


def test_shift_rectangle_from_gaps_add_remove_shrink_and_scroll(studio):
    page, _, _, _, errors = install(studio)
    page.locator('[data-works-type="video"]').click()
    expect(page.locator('.work-card')).to_have_count(24)
    page.locator('.works-multiselect').click()
    cards = page.locator('.work-card')
    first, second, third = [cards.nth(i).bounding_box() for i in range(3)]
    start = {'x':third['x']+third['width']+4, 'y':third['y']+third['height']+4}
    end = {'x':first['x']+2, 'y':first['y']-4}
    assert page.evaluate('p=>!document.elementFromPoint(p.x,p.y)?.closest(".work-card")',start)
    assert page.evaluate('p=>!document.elementFromPoint(p.x,p.y)?.closest(".work-card")',end)
    page.mouse.move(**start)
    page.keyboard.down('Shift')
    page.mouse.move(**end)
    expect(page.locator('.work-select:checked')).to_have_count(3)
    expect(page.locator('.works-marquee')).to_be_visible()
    # 缩小当前矩形应恢复离开范围的卡片，不能把经过的范围全部永久加选。
    page.mouse.move(third['x']+2,third['y']+2)
    expect(page.locator('.work-select:checked')).to_have_count(1)
    page.mouse.move(**end)
    expect(page.locator('.work-select:checked')).to_have_count(3)
    OUT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(OUT/'region-add.png'))
    page.keyboard.up('Shift')
    page.locator('[data-selection-mode="remove"]').click()
    page.mouse.move(second['x']+second['width']+4,second['y']+second['height']+4)
    page.keyboard.down('Shift')
    page.mouse.move(**end)
    expect(page.locator('.work-select:checked')).to_have_count(1)
    expect(cards.nth(2).locator('.work-select')).to_be_checked()
    page.screenshot(path=str(OUT/'region-remove.png'))
    page.keyboard.up('Shift')
    # Escape 撤销本轮减选，保留开始前的选择。
    page.mouse.move(**start)
    page.keyboard.down('Shift')
    page.mouse.move(**end)
    expect(page.locator('.work-select:checked')).to_have_count(0)
    page.keyboard.press('Escape')
    page.keyboard.up('Shift')
    expect(page.locator('.work-select:checked')).to_have_count(1)
    page.locator('[data-selection-mode="add"]').click()
    page.mouse.move(**start)
    page.keyboard.down('Shift')
    viewport = page.locator('[data-page="works"]').bounding_box()
    page.mouse.move(first['x']+2,viewport['y']+viewport['height']-8)
    page.wait_for_function('document.querySelector("[data-page=works]").scrollTop>0')
    page.keyboard.up('Shift')
    assert not errors,errors


def test_upscaled_category_downloads_and_progress_survives_reload(studio):
    page, base, _, _, errors = install(studio)
    items = [dict(id=f'up-{i}',filename=f'clip-{i}-2x.mp4',output=f'/outputs/clip-{i}-2x.mp4',
                  media_type='video',isUpscaleVariant=True,created_at=i) for i in range(3)]
    requests, downloads = [], []

    def api(route):
        path = urlparse(route.request.url).path
        if path == '/api/works/page':
            kind = parse_qs(urlparse(route.request.url).query)['media_type'][0]
            return route.fulfill(json={'items': items if kind == 'upscaled' else [], 'total': 3 if kind == 'upscaled' else 0})
        if path == '/api/works/download-batches':
            downloads.append(route.request.post_data_json)
            return route.fulfill(json={'url':'/api/works/download-batches/ticket249','total':3})
        if path == '/api/works/download-batches/ticket249':
            return route.fulfill(body=b'fixture-zip',content_type='application/zip',headers={'Content-Disposition':'attachment; filename="videos.zip"'})
        if path.startswith('/api/upscale-batches/'):
            requests.append(path)
            return route.fulfill(json={'batch_id':'resume249','status':'done','total':1,'done':1,'failed':0,'skipped':0,'running':0,'items':[]})
        return route.fallback()
    page.route('**/api/**', api)
    page.locator('[data-works-type="upscaled"]').click()
    expect(page.locator('.work-upscale-badge')).to_have_count(3)
    expect(page.locator('.works-upscale-all')).to_be_disabled()
    page.locator('.works-multiselect').click()
    page.locator('.works-select-page').click()
    with page.expect_download():
        page.locator('.works-download-selected').click()
    assert downloads[-1]['filenames'] == [work['filename'] for work in items]
    with page.expect_download():
        page.locator('.works-download-all').click()
    assert downloads[-1] == {'query': '', 'media_type': 'upscaled'}
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / 'upscaled-multiselect.png'))
    page.evaluate("base=>localStorage.setItem('minimax-works-batch:'+base, JSON.stringify({id:'resume249',base}))", base)
    page.reload()
    page.locator('.dock [data-target="works"]').click()
    expect(page.locator('.works-batch-progress')).to_contain_text('已完成 1')
    assert requests and not errors, errors
