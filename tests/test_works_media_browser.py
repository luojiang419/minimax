"""作品类型筛选、200 项分页及图片操作的隔离浏览器验收。"""
from pathlib import Path
from urllib.parse import parse_qs, urlparse


from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/works-media-validation'


def install(studio):
    page, base, _, errors = studio
    page.emulate_media(reduced_motion='reduce')
    works = [dict(id=f'{index:032x}', filename=f'{index:032x}.png' if index % 2 == 0 else f'clip-{index}.mp4',
                  output='/test-image/a.png' if index % 2 == 0 else f'/outputs/clip-{index}.mp4',
                  media_type='image' if index % 2 == 0 else 'video', resolution='512x768',
                  prompt=f'测试作品 {index}', created_at=index, duration=5, job_id='original-job',
                  width=512, height=768, steps=12, seed=0, url='/test-image/a.png')
             for index in range(230)]
    requests = []

    def result(params):
        kind, query = params.get('media_type', ['all'])[0], params.get('query', [''])[0]
        items = [work for work in works if (kind == 'all' or work['media_type'] == kind)
                 and (not query or any(query in str(work[key]) for key in ('id', 'filename', 'prompt')))]
        items.sort(key=lambda item: item['created_at'], reverse=params.get('order', ['desc'])[0] == 'desc')
        offset, limit = int(params.get('offset', ['0'])[0]), int(params.get('limit', ['24'])[0])
        return {'items': items[offset:offset + limit], 'total': len(items), 'offset': offset, 'limit': limit}

    def api(route):
        path = urlparse(route.request.url).path
        if path == '/api/node-info':
            return route.fulfill(json={'api': 'minimax-compute-node', 'version': 1})
        if path == '/api/works/page':
            params = parse_qs(urlparse(route.request.url).query)
            requests.append(params)
            return route.fulfill(json=result(params))
        if path == '/api/image-studio/jobs/original-job':
            return route.fulfill(json={'id': 'original-job', 'prompt': '图片回填测试', 'size': '512x768',
                                      'steps': 12, 'total': 2, 'seed': 0, 'references': []})
        if path.startswith('/api/image-studio/images/'):
            image_id = path.split('/')[-1]
            if route.request.method == 'DELETE':
                works[:] = [work for work in works if work['id'] != image_id]
                return route.fulfill(json={'deleted': True})
            return route.fulfill(json=next(work for work in works if work['id'] == image_id))
        return route.fallback()

    page.route('**/api/**', api)
    bridge = """<script>
        window.__mediaCommands=[];
            const original=window.__TAURI__.core.invoke;
            window.__TAURI__.core.invoke=async(command,args={})=>{
                window.__mediaCommands.push({command,args});
                if(['service_status','service_endpoint'].includes(command))return {running:!window.__mediaOffline,web_url:location.origin};
                if(command==='list_local_works')return window.__offlineWorks;
                if(command==='download_work'||command==='open_work_video_path')return {saved:!!window.__mediaSaveSuccess,path:'C:/fixture/saved.png'};
                if(command==='delete_local_image_work')return;
                return original(command,args);
            };
    </script>"""
    def document(route):
        response = route.fetch()
        route.fulfill(response=response, body=response.text().replace('</head>', bridge + '</head>'))
    page.route('**/desktop/index.html', document)
    page.set_viewport_size({'width': 1440, 'height': 900})
    page.goto(base + '/desktop/index.html')
    page.locator('.dock [data-target="works"]').click()
    expect(page.locator('.work-card')).to_have_count(24)
    return page, base, works, requests, errors


def test_types_200_pagination_image_operations_and_edit(studio):
    page, _, works, requests, errors = install(studio)
    expect(page.locator('.works-page-info')).to_contain_text('230')
    page.locator('.works-page-size').select_option('200')
    expect(page.locator('.work-card')).to_have_count(200)
    page.locator('[data-works-page="next"]').click()
    expect(page.locator('.work-card')).to_have_count(30)
    page.get_by_role("combobox", name="作品类型筛选").select_option("image")
    expect(page.locator('.work-card')).to_have_count(115)
    expect(page.locator('.works-page-info')).to_contain_text('第 1 / 1 页')
    assert requests[-1]['media_type'] == ['image'] and requests[-1]['offset'] == ['0']
    assert page.locator('.work-card button', has_text='超分').count() == 0
    assert page.locator('.work-card video').count() == 0
    page.locator('.work-card').first.click()
    expect(page.locator('[data-work-detail="spec"]')).to_have_text('512 × 768')
    page.locator('.work-card .work-image').first.dblclick()
    expect(page.locator('.player-modal')).to_have_class('modal-layer player-modal open')
    assert page.locator('.fullscreen-stage img').count() == 1
    assert page.locator('.player-toggle').is_hidden()
    page.locator('[aria-label="关闭播放器"]').click()
    card = page.locator('.work-card').first
    image_id = card.get_attribute('data-work-id')
    card.get_by_role('button', name='下载', exact=True).click()
    command = page.evaluate("window.__mediaCommands.findLast(item=>item.command==='download_work')")
    assert command['args']['sourceFilename'] == image_id + '.png'
    card.get_by_role('button', name='更多操作').click()
    card.get_by_role('button', name='打开图片路径', exact=True).click()
    page.locator('[data-inspector-action="prompt"]').click()
    expect(page.locator('.prompt-dialog p')).to_contain_text('测试作品')
    page.locator('[aria-label="关闭提示词"]').click()
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / 'images.png'))
    card.get_by_role('button', name='更多操作').click()
    card.get_by_role('button', name='重新编辑', exact=True).click()
    frame = page.frame_locator('.image-studio-frame')
    expect(frame.locator('#prompt')).to_have_value('图片回填测试')
    expect(frame.locator('#size')).to_have_value('512x768')
    expect(frame.locator('#seed')).to_have_value('0')
    expect(frame.locator('#count')).to_have_value('2')
    page.locator('.dock [data-target="works"]').click()
    page.once('dialog', lambda dialog: dialog.accept())
    card.get_by_role('button', name='更多操作').click()
    card.get_by_role('button', name='删除', exact=True).click()
    expect(page.locator('.work-card')).to_have_count(114)
    assert not any(work['id'] == image_id for work in works)
    page.get_by_role("combobox", name="作品类型筛选").select_option("video")
    expect(page.locator('.work-card')).to_have_count(115)
    assert page.locator('.work-card button', has_text='超分').count() == 115
    page.locator('.works-search').fill('clip-1.mp4')
    expect(page.locator('.work-card')).to_have_count(1)
    page.locator('.works-search-clear').click()
    expect(page.locator('.work-card')).to_have_count(115)
    page.get_by_role("combobox", name="作品类型筛选").select_option("all")
    expect(page.locator('.work-card')).to_have_count(200)
    page.screenshot(path=str(OUT / 'all-200.png'))
    page.reload()
    expect(page.locator('.works-page-size')).to_have_value('200')
    assert not errors, errors


def test_offline_filter_and_image_preview(studio):
    page, _, works, _, errors = install(studio)
    image = next(work for work in works if work['media_type'] == 'image')
    page.evaluate('value=>{window.__mediaOffline=true;window.__offlineWorks={items:[value],total:1};}', image)
    page.get_by_role("combobox", name="作品类型筛选").select_option("image")
    expect(page.locator('.work-card')).to_have_count(1)
    expect(page.locator('.works-status')).to_contain_text('离线浏览')
    command = page.evaluate("window.__mediaCommands.findLast(item=>item.command==='list_local_works')")
    assert command['args']['mediaType'] == 'image'
    page.locator('.work-card .work-image').dblclick()
    expect(page.locator('.fullscreen-stage img')).to_be_visible()
    page.locator('[aria-label="关闭播放器"]').click()
    page.set_viewport_size({'width': 820, 'height': 900})
    expect(page.get_by_role("combobox", name="作品类型筛选")).to_have_value("image")
    page.screenshot(path=str(OUT / 'offline-narrow.png'))
    assert not errors, errors


def test_successful_image_and_video_save_do_not_open_dialog(studio):
    page, _, _, _, errors = install(studio)
    dialogs = []

    def handle_dialog(dialog):
        dialogs.append(dialog.message)
        dialog.accept()

    page.on('dialog', handle_dialog)
    page.evaluate('window.__mediaSaveSuccess=true')
    for kind in ('image', 'video'):
        page.get_by_role("combobox", name="作品类型筛选").select_option(kind)
        expect(page.locator('.work-card')).to_have_count(24)
        before = page.evaluate("window.__mediaCommands.filter(item=>item.command==='download_work').length")
        button = page.locator('.work-card').first.get_by_role('button', name='下载', exact=True)
        button.click()
        page.wait_for_function("count=>window.__mediaCommands.filter(item=>item.command==='download_work').length>count", arg=before)
        expect(button).to_be_enabled()
    assert dialogs == []
    assert not errors, errors



def test_compact_video_card_and_original_name(studio):
    page, _, works, _, errors = install(studio)
    original = 'node-4fdf4713a48ab75dd2a9123456789012.mp4'
    work = works[-1]
    work.update(filename=original, source_filename=original, created_at=1796193328,
                resolution='0.8MP 9:16 - 672x1216', duration=4.533333, elapsed_seconds=224)
    page.locator('.refresh-works').click()
    card = page.locator('.work-card').first
    title = card.locator('.work-card-heading strong')
    expect(title).to_have_text('H3-20261202-143528.mp4')
    expect(title).to_have_attribute('title', original)
    stats = card.locator('.work-card-stats')
    expect(stats.locator('dd')).to_have_text(['672×1216', '9:16', '0.8 MP', '4.5 秒', '—', '3分44秒'])
    for width in (1440, 820, 560):
        page.set_viewport_size({'width': width, 'height': 900})
        assert stats.locator('> div').evaluate_all("""cells => cells.every(cell => {
            const [label, value] = [...cell.children].map(item => item.getBoundingClientRect());
            return label.top === value.top && value.left >= label.right && value.right <= cell.getBoundingClientRect().right;
        })""")
    page.set_viewport_size({'width': 1440, 'height': 900})
    toggle = card.get_by_role('button', name='更多操作')
    toggle.click()
    menu = card.locator('.work-card-menu')
    expect(menu).to_be_visible()
    expect(menu.get_by_role('button', name='超分')).to_be_visible()
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(toggle).to_be_focused()
    expect(card.get_by_role('button', name='设为视频参考')).to_be_visible()
    assert not errors, errors
