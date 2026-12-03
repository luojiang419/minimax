from pathlib import Path
from urllib.parse import parse_qs, urlparse

from tests.test_image_studio_viewer_browser import expect
from tests.test_works_media_browser import install as install_works

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/work-ratings250'


def install(studio):
    page, base, works, _, errors = install_works(studio)
    state = {'ratings':{},'saves':[],'held':[],'hold':False,'fail':False}

    def complete(route, payload):
        for name in payload['filenames']:
            state['ratings'][name] = payload['rating']
        route.fulfill(json={'items':[{'filename':name,'rating':payload['rating']} for name in payload['filenames']]})

    def api(route):
        path = urlparse(route.request.url).path
        if path == '/api/works/ratings':
            payload = route.request.post_data_json
            state['saves'].append(payload)
            if state['fail']:
                state['fail'] = False
                return route.fulfill(status=500,json={'detail':'fixture disk failure'})
            if state['hold']:
                state['held'].append((route,payload))
                return
            return complete(route,payload)
        if path == '/api/works/page':
            params = parse_qs(urlparse(route.request.url).query)
            kind, query = params.get('media_type',['all'])[0], params.get('query',[''])[0]
            rating = int(params['rating'][0]) if 'rating' in params else None
            items = [{**work,'rating':state['ratings'].get(work['filename'],0)} for work in works
                     if (kind == 'all' or work['media_type'] == kind)
                     and (not query or any(query in str(work[key]) for key in ['id','filename','prompt']))]
            items = [item for item in items if rating is None or (item['rating'] > 0 if rating == -1 else item['rating'] == rating)]
            items.sort(key=lambda item:item['created_at'],reverse=params.get('order',['desc'])[0] == 'desc')
            offset,limit = int(params.get('offset',['0'])[0]),int(params.get('limit',['24'])[0])
            return route.fulfill(json={'items':items[offset:offset+limit],'total':len(items)})
        return route.fallback()
    page.route('**/api/**',api)
    page.locator('.refresh-works').click()
    expect(page.locator('.work-card')).to_have_count(24)
    return page,base,works,state,complete,errors


def test_single_batch_numpad_persistence_and_star_filters(studio):
    page,_,_,state,_,errors = install(studio)
    page.get_by_role("combobox", name="作品类型筛选").select_option("video")
    first = page.locator('.work-card').first
    video_name = first.locator('.work-info strong').inner_text()
    first.click()
    page.keyboard.press('3')
    badge = first.locator('.work-rating-badge')
    expect(badge).to_have_attribute('data-rating','3')
    expect(badge).to_have_css('top', '8px')
    expect(badge).to_have_css('right', '8px')
    expect(badge).to_have_css('background-color', 'rgba(20, 22, 21, 0.667)')
    expect(page.locator('.inspector-rating')).to_have_attribute('aria-label','3 星')
    page.wait_for_function('document.querySelector(".works-rating-notice").textContent.includes("3 星")')
    assert state['ratings'][video_name] == 3
    page.get_by_role("combobox", name="作品类型筛选").select_option("image")
    expect(page.locator('.work-card')).to_have_count(24)
    expect(page.locator('.work-card').first.locator('.work-card-heading span')).to_contain_text('图片')
    page.locator('.work-card').first.click()
    page.keyboard.press('5')
    page.wait_for_function('document.querySelector(".works-rating-notice").textContent.includes("5 星")')
    page.locator('.works-multiselect').click()
    for i in range(2):
        page.locator('.work-select').nth(i).check()
    page.keyboard.press('Numpad4')
    page.wait_for_function('document.querySelector(".works-rating-notice").textContent.includes("4 星")')
    assert state['saves'][-1]['rating'] == 4 and len(state['saves'][-1]['filenames']) == 2
    page.reload()
    page.locator('.dock [data-target="works"]').click()
    stars = page.get_by_role('group', name='筛选星级')
    expect(stars.get_by_role('button')).to_have_count(5)
    expect(page.locator('.works-page-info + .works-rating-filter')).to_be_visible()
    four_stars = stars.get_by_role('button', name='筛选 4 星')
    four_stars.click()
    expect(four_stars).to_have_attribute('aria-pressed', 'true')
    assert stars.get_by_role('button').all_text_contents() == ['★', '★', '★', '★', '☆']
    expect(page.locator('.work-card')).to_have_count(2)
    expect(page.locator('.work-rating-badge:not([hidden])')).to_have_count(2)
    stars.get_by_role('button', name='筛选 3 星').click()
    expect(page.locator('.work-card')).to_have_count(1)
    expect(page.locator('.work-rating-badge:not([hidden])')).to_have_attribute('data-rating', '3')
    four_stars.click()
    expect(page.locator('.work-card')).to_have_count(2)
    four_stars.click()
    expect(page.locator('.works-page-info')).to_contain_text('230')
    assert stars.get_by_role('button').all_text_contents() == ['☆'] * 5
    four_stars.click()
    expect(page.locator('.work-card')).to_have_count(2)
    page.locator('.work-card').first.click()
    page.keyboard.press('0')
    expect(page.locator('.work-card')).to_have_count(1)
    page.get_by_role('button', name='筛选 5 星').click()
    expect(page.locator('.work-card')).to_have_count(0)
    expect(page.locator('.works-empty')).to_contain_text('筛选条件')
    OUT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(OUT/'rating-filter.png'))
    assert not errors,errors


def test_fullscreen_rating_only_changes_current_image_and_video(studio):
    page,_,_,state,_,errors = install(studio)
    for kind in ['image','video']:
        page.get_by_role("combobox", name="作品类型筛选").select_option(kind)
        expect(page.locator('.work-card')).to_have_count(24)
        expect(page.locator('.work-card').first.locator('.work-card-heading span')).to_contain_text('图片' if kind == 'image' else '视频')
        first = page.locator('.work-card').first
        name = first.locator('.work-info strong').inner_text()
        first.click()
        page.locator('.works-multiselect').click()
        page.locator('.work-select').nth(1).check()
        page.locator('.work-select').nth(2).check()
        page.locator('.large-preview').click()
        expect(page.locator('.player-modal')).to_have_class('modal-layer player-modal open')
        page.keyboard.press('5')
        expect(page.locator('.player-rating-badge')).to_have_attribute('data-rating','5')
        page.wait_for_function('document.querySelector(".works-rating-notice").textContent.includes("1 个作品标为 5 星")')
        assert state['saves'][-1] == {'filenames':[name],'rating':5}
        page.keyboard.press('0')
        expect(page.locator('.player-rating-badge')).to_be_hidden()
        page.wait_for_function('document.querySelector(".works-rating-notice").textContent.includes("已清除 1")')
        page.locator('[aria-label="关闭播放器"]').click()
        page.keyboard.press('Escape')
    assert not errors,errors


def test_rating_shortcuts_ignore_search_and_other_dialogs(studio):
    page,_,_,state,_,errors = install(studio)
    page.locator('.work-card').first.click()
    page.locator('.works-search').focus()
    page.keyboard.type('12345')
    assert state['saves'] == []
    page.locator('.works-search-clear').click()
    expect(page.locator('.work-card')).to_have_count(24)
    page.locator('.works-upscale-all').click()
    page.keyboard.press('2')
    assert state['saves'] == []
    page.locator('.works-upscale-dialog button[value="cancel"]').click()
    page.get_by_role('button', name='筛选 4 星').focus()
    page.keyboard.press('4')
    assert state['saves'] == []
    assert not errors,errors


def test_rapid_ratings_last_key_wins_and_failure_rolls_back(studio):
    page,_,_,state,complete,errors = install(studio)
    first = page.locator('.work-card').first
    name = first.locator('.work-info strong').inner_text()
    first.click()
    state['hold'] = True
    page.keyboard.press('5')
    page.keyboard.press('1')
    expect(first.locator('.work-rating-badge')).to_have_attribute('data-rating','1')
    assert len(state['held']) == 1
    state['hold'] = False
    complete(*state['held'].pop())
    page.wait_for_function('document.querySelector(".works-rating-notice").textContent.includes("1 星")')
    assert state['ratings'][name] == 1 and [item['rating'] for item in state['saves']] == [5,1]
    state['fail'] = True
    page.keyboard.press('4')
    page.wait_for_function('document.querySelector(".works-rating-notice").textContent.includes("星级保存失败")')
    expect(first.locator('.work-rating-badge')).to_have_attribute('data-rating','1')
    assert state['ratings'][name] == 1
    assert not errors,errors
