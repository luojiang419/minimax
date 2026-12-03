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
    page.get_by_role("combobox", name="作品类型筛选").select_option("video")
    expect(page.locator('.work-card')).to_have_count(24)
    page.locator('.works-multiselect').click()
    page.locator('.work-card .work-select').nth(0).check()
    expect(page.locator('.works-selection-count')).to_have_text('已选择 1 个作品')
    page.keyboard.down('Shift')
    page.locator('.work-card').nth(2).hover()
    page.keyboard.up('Shift')
    expect(page.locator('.works-selection-count')).to_have_text('已选择 3 个作品')
    page.locator('[data-works-page="next"]').click()
    expect(page.locator('.works-page-info')).to_contain_text('第 2 /')
    page.locator('.work-card .work-select').nth(0).check()
    expect(page.locator('.works-selection-count')).to_have_text('已选择 4 个作品')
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
    expect(page.locator('.works-selection-count')).to_have_text('已选择 0 个作品')
    assert not errors, errors


def test_shift_range_automatically_adds_removes_reverses_and_restores(studio):
    page, _, _, _, errors = install(studio)
    page.get_by_role("combobox", name="作品类型筛选").select_option("video")
    expect(page.locator('.work-card')).to_have_count(24)
    page.locator('.works-multiselect').click()
    cards = page.locator('.work-card')
    assert page.locator('[data-selection-mode],.works-marquee').count() == 0
    cards.nth(0).locator('.work-select').check()
    page.keyboard.down('Shift')
    # 只跳到第二行终点，必须按列表补齐 0..6，不能变成矩形或逐个 hover。
    cards.nth(6).hover()
    expect(page.locator('.work-select:checked')).to_have_count(7)
    cards.nth(2).hover()
    expect(page.locator('.work-select:checked')).to_have_count(3)
    cards.nth(6).hover()
    expect(page.locator('.work-select:checked')).to_have_count(7)
    OUT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(OUT/'range-add.png'))
    page.keyboard.up('Shift')
    cards.nth(10).locator('.work-select').check()
    cards.nth(2).locator('.work-select').uncheck()
    page.keyboard.down('Shift')
    cards.nth(5).hover()
    expect(page.locator('.work-select:checked')).to_have_count(4)
    expect(cards.nth(10).locator('.work-select')).to_be_checked()
    cards.nth(3).hover()
    expect(page.locator('.work-select:checked')).to_have_count(6)
    expect(cards.nth(4).locator('.work-select')).to_be_checked()
    cards.nth(0).hover()
    expect(page.locator('.work-select:checked')).to_have_count(5)
    expect(cards.nth(1).locator('.work-select')).not_to_be_checked()
    page.screenshot(path=str(OUT/'range-remove.png'))
    page.keyboard.press('Escape')
    expect(page.locator('.work-select:checked')).to_have_count(0)
    expect(page.locator('.works-multiselect')).to_have_attribute('aria-pressed', 'false')
    cards.nth(6).hover()
    expect(page.locator('.work-select:checked')).to_have_count(0)
    page.keyboard.up('Shift')
    page.locator('.works-multiselect').click()
    cards.nth(5).locator('.work-select').check()
    page.keyboard.down('Shift')
    cards.nth(1).hover()
    expect(page.locator('.work-select:checked')).to_have_count(5)
    cards.nth(8).hover()
    expect(page.locator('.work-select:checked')).to_have_count(4)
    expect(cards.nth(1).locator('.work-select')).not_to_be_checked()
    page.keyboard.up('Shift')
    assert not errors,errors


def test_escape_clears_mixed_cross_page_selection_and_respects_dialog(studio):
    page, _, _, _, errors = install(studio)
    page.locator('.works-multiselect').click()
    page.locator('.work-select').nth(0).check()
    page.locator('.work-select').nth(1).check()
    page.locator('[data-works-page="next"]').click()
    expect(page.locator('.works-page-info')).to_contain_text('第 2 /')
    page.locator('.work-select').first.check()
    expect(page.locator('.works-selection-count')).to_have_text('已选择 3 个作品')
    page.keyboard.press('Escape')
    expect(page.locator('.works-selection-count')).to_have_text('已选择 0 个作品')
    expect(page.locator('.works-multiselect')).to_have_attribute('aria-pressed', 'false')
    expect(page.locator('.works-multiselect')).to_have_text('多选')
    expect(page.locator('.works-selection-actions')).to_be_hidden()
    expect(page.locator('.works-selection-bar')).to_be_hidden()
    expect(page.locator('.work-select').first).to_be_hidden()
    expect(page.locator('.works-download-selected')).to_be_disabled()
    expect(page.locator('.works-upscale-selected')).to_be_disabled()
    page.locator('[data-works-page="previous"]').click()
    expect(page.locator('.works-page-info')).to_contain_text('第 1 /')
    expect(page.locator('.work-select:checked')).to_have_count(0)
    page.locator('.works-multiselect').click()
    page.locator('.work-select').first.check()
    page.locator('.works-upscale-all').click()
    expect(page.locator('.works-upscale-dialog')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('.works-upscale-dialog')).not_to_be_visible()
    expect(page.locator('.works-selection-count')).to_have_text('已选择 1 个作品')
    page.keyboard.press('Escape')
    expect(page.locator('.work-select:checked')).to_have_count(0)
    expect(page.locator('.works-multiselect')).to_have_attribute('aria-pressed', 'false')
    page.locator('.works-multiselect').click()
    page.keyboard.press('Escape')
    expect(page.locator('.works-multiselect')).to_have_attribute('aria-pressed', 'false')
    assert not errors,errors


def test_shift_click_drag_and_edge_scroll_without_mode_switch(studio):
    page, _, _, _, errors = install(studio)
    page.get_by_role("combobox", name="作品类型筛选").select_option("video")
    expect(page.locator('.work-card')).to_have_count(24)
    cards = page.locator('.work-card')
    # 普通浏览先点击作品，再按 Shift，也应自然进入区间多选。
    cards.nth(1).click()
    page.keyboard.down('Shift')
    cards.nth(4).hover()
    expect(page.locator('.work-select:checked')).to_have_count(4)
    page.keyboard.up('Shift')
    page.locator('.works-multiselect').click()
    # 不先点多选也可按 Shift 点击起点，然后松开鼠标滑到终点。
    page.keyboard.down('Shift')
    cards.nth(0).click()
    expect(page.locator('.work-select:checked')).to_have_count(1)
    cards.nth(6).hover()
    expect(page.locator('.work-select:checked')).to_have_count(7)
    page.keyboard.up('Shift')
    # 已选起点的 Shift 按下/拖动直接减选，鼠标抬起不能再次切换。
    page.keyboard.down('Shift')
    cards.nth(1).hover()
    page.mouse.down()
    cards.nth(5).hover()
    expect(page.locator('.work-select:checked')).to_have_count(2)
    page.mouse.up()
    page.keyboard.up('Shift')
    expect(page.locator('.work-select:checked')).to_have_count(2)
    page.locator('.works-selection-clear').click()
    cards.nth(0).locator('.work-select').check()
    page.keyboard.down('Shift')
    viewport = page.locator('[data-page="works"]').bounding_box()
    first = cards.nth(0).bounding_box()
    page.mouse.move(first['x']+20,viewport['y']+viewport['height']-8)
    page.wait_for_function('document.querySelector("[data-page=works]").scrollTop>0')
    page.keyboard.up('Shift')
    assert not errors,errors


def test_first_image_can_be_selected_downloaded_and_mixed_with_videos(studio):
    page, _, works, _, errors = install(studio)
    image = next(work for work in reversed(works) if work['media_type'] == 'image')
    image['created_at'] = 999999
    page.locator('.refresh-works').click()
    first = page.locator('.work-card').first
    expect(first).to_have_attribute('data-work-id', image['id'])
    page.locator('.works-multiselect').click()
    first.locator('.work-select').check()
    expect(page.locator('.works-selection-count')).to_have_text('已选择 1 个作品')
    expect(page.locator('.works-upscale-selected')).to_be_disabled()
    page.locator('.works-download-selected').click()
    page.wait_for_function("filename=>window.__mediaCommands.some(row=>row.command==='download_work'&&row.args.sourceFilename===filename)",arg=image['filename'])
    expect(page.locator('.works-download-selected')).to_be_enabled()
    video = next(work for work in reversed(works) if work['media_type'] == 'video')
    video_card = page.locator(f'.work-card[data-work-id="{video["id"]}"]')
    page.keyboard.down('Shift')
    video_card.hover()
    expect(page.locator('.work-select:checked')).to_have_count(2)
    page.keyboard.up('Shift')
    calls = []

    def batch(route):
        if route.request.method == 'POST':
            calls.append(route.request.post_data_json)
        route.fulfill(json={'batch_id':'mixed249','status':'done','total':1,'running':0,'done':1,'skipped':0,'failed':0,'items':[]})
    page.route('**/api/upscale-batches**',batch)
    page.locator('.works-upscale-selected').click()
    expect(page.locator('.works-batch-progress')).to_contain_text('已完成 1')
    assert calls == [{'filenames':[video['filename']],'mode':'skip'}]
    assert not errors,errors


def test_inspector_stays_fixed_and_scrolls_internally_on_short_screens(studio):
    page, _, _, _, errors = install(studio)
    page.get_by_role("combobox", name="作品类型筛选").select_option("video")
    expect(page.locator('.work-card')).to_have_count(24)
    page.locator('.work-card').first.click()
    panel = page.locator('.works-layout > .inspector')
    page.wait_for_function('parseFloat(getComputedStyle(document.querySelector("[data-page=works]")).getPropertyValue("--works-inspector-top"))>0')
    before = panel.bounding_box()
    grid = page.locator('.works-grid').bounding_box()
    page.mouse.move(grid['x'] + 30, grid['y'] + 40)
    page.mouse.wheel(0, 650)
    page.wait_for_function('document.querySelector("[data-page=works]").scrollTop>500')
    assert abs(panel.bounding_box()['y'] - before['y']) < 2
    page.locator('[data-page="works"]').evaluate('(e)=>e.scrollTop=e.scrollHeight')
    page.wait_for_function('(top)=>Math.abs(document.querySelector(".inspector").getBoundingClientRect().top-top)<2', arg=before['y'])
    # 较矮窗口和工具栏变高时，面板仍在工具栏下方，操作区可内部滚动到达。
    page.set_viewport_size({'width': 1280, 'height': 560})
    page.locator('.works-multiselect').click()
    page.wait_for_function('()=>{const e=document.querySelector(".inspector"),p=document.querySelector("[data-page=works]"),t=document.querySelector(".works-toolbar");return e.scrollHeight>e.clientHeight&&e.getBoundingClientRect().bottom<=p.getBoundingClientRect().bottom+1&&e.getBoundingClientRect().top>=t.getBoundingClientRect().bottom-1;}')
    assert panel.bounding_box()['y'] >= page.locator('.works-toolbar').bounding_box()['y'] + page.locator('.works-toolbar').bounding_box()['height'] - 1
    scroll = page.locator('[data-page="works"]').evaluate('(e)=>e.scrollTop')
    panel.evaluate('(e)=>e.scrollTop=e.scrollHeight')
    expect(page.locator('[data-inspector-action="delete"]')).to_be_in_viewport()
    assert page.locator('[data-page="works"]').evaluate('(e)=>e.scrollTop') == scroll
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT/'inspector-fixed-short.png'))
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
    page.get_by_role("combobox", name="作品类型筛选").select_option("upscaled")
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
