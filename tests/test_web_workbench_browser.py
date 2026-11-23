"""最新 Web 工作台：隔离数据验证分页、图片操作、任务及响应式布局，不调用 GPU。"""
import base64
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/web-workbench-validation'
SPEC = '0.2MP 16:9 - 608x352'


def install(studio):
    page, base, _, errors = studio
    page.emulate_media(reduced_motion='reduce')
    works = [{'id': f'{index:032x}', 'filename': f'{index:032x}.png' if index % 2 == 0 else f'clip-{index}.mp4',
                  'output': '/test-image/a.png' if index % 2 == 0 else f'/outputs/clip-{index}.mp4',
                  'media_type': 'image' if index % 2 == 0 else 'video', 'resolution': '800x600',
                  'prompt': f'测试作品 {index}', 'user_brief': f'原始需求 {index}', 'created_at': index, 'duration': 5,
                  'job_id': 'original-job', 'width': 800, 'height': 600, 'steps': 12, 'seed': 0, 'url': '/test-image/a.png'}
             for index in range(230)]
    data = {'works':works, 'requests':[], 'held':[], 'hold':False, 'failed':False, 'deleted':[], 'submissions':[], 'canceled':[],
            'jobs':[{'id': 'running-video', 'status': 'running', 'phase': 'sampling', 'prompt': '运行中视频',
                         'created_at': time.time()-20, 'started_at': time.time()-10, 'run_seconds': 10,
                         'steps': 12, 'resolution': SPEC, 'sampling_timing': {'completed_steps':3, 'total_steps':12}}]}

    def api(route):
        path = urlparse(route.request.url).path
        if path == '/api/config':
            return route.fulfill(json={'resolutions':[SPEC], 'defaults':{'resolution':SPEC, 'duration':2, 'steps':12}})
        if path == '/api/status':
            return route.fulfill(json={'ready':True, 'h3_nodes':{'ok':True, 'missing':[]}})
        if path == '/api/works/page':
            params = parse_qs(urlparse(route.request.url).query)
            data['requests'].append(params)
            if data['failed']:
                return route.fulfill(status=503, json={'detail':'暂时不可用'})
            kind, query = params.get('media_type', ['all'])[0], params.get('query', [''])[0]
            items = [work for work in data['works'] if (kind == 'all' or work['media_type'] == kind)
                     and (not query or query in work['prompt'] or query in work['filename'])]
            items.sort(key=lambda item:item['created_at'], reverse=params.get('order',['desc'])[0]=='desc')
            offset, limit = int(params['offset'][0]), int(params['limit'][0])
            result = {'items':items[offset:offset+limit], 'total':len(items)}
            if data['hold']:
                data['held'].append((route,result))
                return
            return route.fulfill(json=result)
        if path == '/api/jobs':
            return route.fulfill(json={'items':data['jobs']})
        if path == '/api/prompt-optimizer/status':
            return route.fulfill(json={'enabled':False})
        if path == '/api/generate-upload':
            data['submissions'].append(route.request.post_data_buffer.decode('utf-8',errors='replace'))
            job = {'id': 'new-video','status': 'queued','phase': 'queued','prompt': '新的视频描述','created_at': time.time(),'steps': 12}
            data['jobs'].append(job)
            return route.fulfill(json=job)
        if path.startswith('/api/jobs/'):
            job_id=path.split('/')[-1]
            if route.request.method == 'DELETE':
                data['canceled'].append(job_id)
                data['jobs'][:]=[item for item in data['jobs'] if item['id']!=job_id]
                return route.fulfill(json={'status':'canceled'})
            return route.fulfill(json=next((item for item in data['jobs'] if item['id']==job_id),{'id':job_id,'status':'canceled'}))
        if path == '/api/image-studio/jobs/original-job':
            return route.fulfill(json={'id':'original-job', 'prompt':'图片原任务描述', 'size':'800x600',
                                       'steps':12, 'total':2, 'seed':0, 'references':[]})
        if path.startswith('/api/image-studio/images/'):
            image_id = path.split('/')[-1]
            if route.request.method == 'DELETE':
                data['deleted'].append(image_id)
                data['works'][:] = [work for work in data['works'] if work['id'] != image_id]
                return route.fulfill(json={'deleted':True})
            return route.fulfill(json=next(work for work in data['works'] if work['id']==image_id))
        return route.fallback()

    page.route('**/api/**',api)
    page.goto(base + '/legacy.html')
    expect(page.locator('#taskList [data-active-job-id]')).to_have_count(1)
    OUT.mkdir(parents=True,exist_ok=True)
    return page, base, data, errors


def open_works(page):
    page.locator('[data-view-target="works"]').click()
    expect(page.locator('#works .work-card')).to_have_count(24)


def test_media_pagination_search_order_and_image_actions(studio):
    page, base, data, errors = install(studio)
    open_works(page)
    page.locator('#worksPageSize').select_option('200')
    expect(page.locator('#works .work-card')).to_have_count(200)
    page.locator('#worksNext').click()
    expect(page.locator('#works .work-card')).to_have_count(30)
    page.locator('[data-works-type="image"]').click()
    expect(page.locator('#works .work-card')).to_have_count(115)
    assert page.locator('#works .work-card').first.bounding_box()['height'] >= 230
    expect(page.locator('#worksPageInfo')).to_contain_text('第 1 / 1 页')
    assert page.locator('#works video').count() == 0
    card = page.locator('#works .work-card').first
    image_id = card.get_attribute('data-id')
    card.click()
    expect(page.locator('#workImageDialog')).to_be_visible()
    page.wait_for_function('document.querySelector("#workImage").naturalWidth === 800')
    page.locator('#workImageZoom').click()
    expect(page.locator('#workImageDialog')).to_have_class('work-image-dialog zoomed')
    page.locator('#workImageNext').click()
    assert page.locator('#workImageDialog').get_attribute('class') == 'work-image-dialog'
    expect(page.locator('#workImageDownload')).to_have_attribute('download',f'{226:032x}.png')
    page.locator('#closeWorkImage').click()
    card.get_by_role('button',name='作品菜单').click()
    expect(page.locator('#workMenuLayer a')).to_have_attribute('href','/test-image/a.png')
    page.once('dialog',lambda dialog:dialog.accept())
    page.locator('[data-delete]').click()
    expect(page.locator('#works .work-card')).to_have_count(114)
    assert data['deleted']==[image_id]
    page.locator('[data-works-type="video"]').click()
    expect(page.locator('#works .work-card')).to_have_count(115)
    page.locator('#worksSearch').fill('clip-1.mp4')
    expect(page.locator('#works .work-card')).to_have_count(1)
    page.locator('#clearWorksSearch').click()
    expect(page.locator('#works .work-card')).to_have_count(115)
    page.locator('#worksOrder').select_option('asc')
    expect(page.locator('#works .work-card').first).to_have_attribute('data-id',f'{1:032x}')
    page.locator('[data-works-type="image"]').click()
    expect(page.locator('#works .work-card')).to_have_count(114)
    page.screenshot(path=str(OUT/'works-desktop.png'))
    page.locator('#works .work-card').first.get_by_role('button',name='作品菜单').click()
    page.locator('[data-reedit]').click()
    page.wait_for_url(base+'/image-studio/**')
    expect(page.locator('#prompt')).to_have_value('图片原任务描述')
    expect(page.locator('#seed')).to_have_value('0')
    expect(page.locator('#count')).to_have_value('2')
    page.goto(base+'/legacy.html')
    expect(page.locator('#worksPageSize')).to_have_value('200')
    assert not errors,errors


def test_clear_and_task_collapse_preserve_submitted_work(studio):
    page, _, data, errors = install(studio)
    page.locator('#prompt').fill('需要清空的输入')
    page.locator('#duration').fill('4')
    page.locator('#seed').evaluate("element=>element.value='123'")
    page.evaluate('window.keptTask=document.querySelector("[data-active-job-id]")')
    page.locator('#toggleTasks').click()
    expect(page.locator('#toggleTasks')).to_have_attribute('aria-expanded','false')
    assert page.locator('#taskList').evaluate('element=>element.inert')
    page.locator('#toggleTasks').click()
    page.locator('#clearInput').click()
    expect(page.locator('#prompt')).to_have_value('')
    expect(page.locator('#duration')).to_have_value('4')
    expect(page.locator('#seed')).to_have_value('123')
    expect(page.locator('#taskList [data-active-job-id]')).to_have_count(1)
    page.wait_for_function('document.querySelector("[data-task-elapsed]").textContent !== "耗时 10秒"')
    page.wait_for_timeout(3200)
    assert page.evaluate('window.keptTask === document.querySelector("[data-active-job-id]")')
    assert not data['deleted']
    page.screenshot(path=str(OUT/'video-desktop.png'))
    page.reload()
    expect(page.locator('#prompt')).to_have_value('')
    expect(page.locator('#duration')).to_have_value('4')
    expect(page.locator('#seed')).to_have_value('123')
    assert not errors,errors


@pytest.mark.parametrize('width,height',[(1920,1080),(1280,800),(960,640),(820,640),(760,640),(390,844),(320,568)])
def test_responsive_video_works_and_tasks(studio,width,height):
    page, _, _, errors = install(studio)
    page.set_viewport_size({'width':width,'height':height})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    expect(page.locator('#generate')).to_be_in_viewport()
    expect(page.locator('#clearInput')).to_be_visible()
    for selector in ('#addReference','#addReferenceVideo','#addReferenceAudio'):
        expect(page.locator(selector)).to_be_in_viewport()
    prompt = page.locator('#prompt')
    prompt.scroll_into_view_if_needed()
    expect(prompt).to_be_in_viewport()
    if width<=760:
        expect(page.locator('#duration')).to_be_visible()
        page.locator('[data-mobile-target="tasks"]').click()
        expect(page.locator('#taskList')).to_be_visible()
        page.locator('[data-mobile-target="works"]').click()
    else:
        expect(page.locator('#toggleTasks')).to_be_in_viewport()
        expect(page.locator('#duration')).to_be_in_viewport()
        page.locator('[data-view-target="works"]').click()
    expect(page.locator('#works .work-card')).to_have_count(24)
    expect(page.locator('#worksNext')).to_be_in_viewport()
    expect(page.locator('#worksSearch')).to_be_in_viewport()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=str(OUT/f'works-{width}.png'))
    if width<=760:
        page.locator('[data-mobile-target="create"]').click()
    else:
        page.locator('[data-view-target="video"]').click()
    page.screenshot(path=str(OUT/f'video-{width}.png'))
    assert not errors,errors


def test_video_submission_draft_playback_and_cancel(studio):
    page, _, data, errors = install(studio)
    open_works(page)
    page.locator('[data-works-type="video"]').click()
    expect(page.locator('#works .work-card')).to_have_count(24)
    page.locator('#works .work-card').first.click()
    expect(page.locator('body')).to_have_attribute('data-view','video')
    expect(page.locator('#video')).to_be_visible()
    expect(page.locator('#video')).to_have_attribute('src','/outputs/clip-229.mp4')
    page.locator('#prompt').fill('新的视频描述')
    page.reload()
    expect(page.locator('#prompt')).to_have_value('新的视频描述')
    page.locator('#generate').click()
    expect(page.locator('#taskList [data-active-job-id="new-video"]')).to_be_visible()
    assert len(data['submissions'])==1
    assert 'name="mode"\r\n\r\nkeyframes' in data['submissions'][0]
    assert '新的视频描述' in data['submissions'][0]
    page.locator('#clearInput').click()
    expect(page.locator('#taskList [data-active-job-id="new-video"]')).to_have_count(1)
    page.once('dialog',lambda dialog:dialog.accept())
    page.locator('[data-cancel-job="new-video"]').click()
    expect(page.locator('#taskList [data-active-job-id="new-video"]')).to_have_count(0)
    assert data['canceled']==['new-video']
    assert not errors,errors


def test_multiple_reference_layout_and_clear(studio):
    page, _, _, errors = install(studio)
    png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
    page.route('**/api/reference-thumbnail',lambda route:route.fulfill(body=png,content_type='image/png'))
    page.locator('#referenceFiles').set_input_files([{'name':f'ref-{i}.png','mimeType':'image/png','buffer':png} for i in range(9)])
    expect(page.locator('#referenceGrid .has-image')).to_have_count(9)
    for width in (960,390,320):
        page.set_viewport_size({'width':width,'height':640})
        page.locator('#prompt').scroll_into_view_if_needed()
        expect(page.locator('#prompt')).to_be_in_viewport()
        expect(page.locator('#generate')).to_be_in_viewport()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.screenshot(path=str(OUT/f'references-{width}.png'))
    page.locator('#clearInput').click()
    expect(page.locator('#referenceGrid .has-image')).to_have_count(0)
    assert page.locator('#referenceFiles').evaluate('element=>element.files.length')==0
    assert not errors,errors


def test_late_response_and_failure_do_not_replace_new_filter_or_tasks(studio):
    page, _, data, errors = install(studio)
    open_works(page)
    data['hold']=True
    page.locator('[data-works-type="video"]').click()
    page.wait_for_function('document.querySelector("[data-works-type=video]").getAttribute("aria-pressed")==="true"')
    page.wait_for_timeout(150)
    data['hold']=False
    page.locator('[data-works-type="image"]').click()
    expect(page.locator('#works .work-image')).to_have_count(24)
    for route,result in data['held']:
        route.fulfill(json=result)
    assert page.locator('#works video').count()==0
    data['failed']=True
    page.locator('#refreshWorks').click()
    expect(page.locator('#worksStatus')).to_contain_text('暂时不可用')
    page.locator('[data-view-target="video"]').click()
    expect(page.locator('#taskList [data-active-job-id]')).to_have_count(1)
    data['failed']=False
    page.locator('[data-view-target="works"]').click()
    page.locator('#refreshWorks').click()
    expect(page.locator('#worksStatus')).to_be_empty()
    assert not errors,errors


def test_deleting_only_item_on_last_page_returns_to_valid_page(studio):
    page, _, data, errors = install(studio)
    data['works'][:]=data['works'][:25]
    open_works(page)
    page.locator('#refreshWorks').click()
    expect(page.locator('#worksPageInfo')).to_contain_text('共 25 个作品')
    page.locator('#worksNext').click()
    expect(page.locator('#works .work-card')).to_have_count(1)
    page.locator('#works .menu-trigger').click()
    page.once('dialog',lambda dialog:dialog.accept())
    page.locator('[data-delete]').click()
    expect(page.locator('#works .work-card')).to_have_count(24)
    expect(page.locator('#worksPrevious')).to_be_disabled()
    expect(page.locator('#worksPageInfo')).to_contain_text('第 1 / 1 页')
    assert not errors,errors


def test_video_reedit_restores_reference_and_discards_late_restore(studio):
    page, _, data, errors = install(studio)
    png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
    item=data['works'][-1]
    item.update(mode='references',reference_images=['original.png'],resolution=SPEC)
    held=[]
    page.route('**/api/reference-input/original.png',lambda route:held.append(route))
    page.route('**/api/reference-thumbnail',lambda route:route.fulfill(body=png,content_type='image/png'))
    open_works(page)
    page.locator('#refreshWorks').click()
    expect(page.locator('#works .work-card').first).to_contain_text('多参考素材')
    page.locator('#works .menu-trigger').first.click()
    page.locator('[data-reedit]').click()
    page.wait_for_timeout(100)
    assert held
    page.locator('[data-view-target="video"]').click()
    page.locator('#prompt').fill('用户刚输入的新需求')
    held.pop().fulfill(body=png,content_type='image/png')
    expect(page.locator('#prompt')).to_have_value('用户刚输入的新需求')
    page.locator('[data-view-target="works"]').click()
    page.locator('#works .menu-trigger').first.click()
    page.locator('[data-reedit]').click()
    page.wait_for_timeout(100)
    held.pop().fulfill(body=png,content_type='image/png')
    expect(page.locator('#prompt')).to_have_value('原始需求 229')
    expect(page.locator('#referenceGrid .has-image')).to_have_count(1)
    expect(page.locator('#seed')).to_have_value('0')
    assert not errors,errors
