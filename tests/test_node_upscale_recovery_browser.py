"""超分在网页刷新后恢复回执；后台已完成时不再永久显示处理中。"""
from urllib.parse import urlparse

import pytest

from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import ROOT, expect

pytest_plugins=('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('receipt',['legacy','saved','server-restarted'])
def test_page_recovers_node_upscale_without_repeating_completed_inference(studio,receipt):
    page,base,data,errors,dialogs=install(studio)
    data['jobs']=[{'id':'upscale-source','status':'done','created_at':1000,'mode':'keyframes',
                   'output':'/outputs/source.mp4','prompt':'a cat','duration':5,'steps':8}]
    record={'sourceId':'upscale-source','status':'running','createdAt':1000}
    if receipt!='legacy':
        record.update(taskId='old-receipt',nodeBase=base,sourceFilename='source.mp4')
    import json
    page.add_init_script("localStorage.setItem('minimax-upscale-records', JSON.stringify(["+json.dumps(record)+"]))")
    starts,queries=[],[]
    def upscale(route):
        path=urlparse(route.request.url).path
        if path=='/api/upscale':
            starts.append(route.request.post_data_json)
            return route.fulfill(json={'task_id':'new-receipt','status':'running'})
        queries.append(path)
        if receipt=='server-restarted' and path.endswith('/old-receipt'):
            return route.fulfill(status=404,json={'detail':'超分任务不存在'})
        return route.fulfill(json={'status':'done','name':'source-2x.mp4','output':'/outputs/source-2x.mp4'})
    page.route('**/api/upscale**',upscale)
    page.reload()
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="workbench"]').click()
    card=page.locator('.task-card[data-job-id="upscale-source"]')
    expect(card.get_by_role('button',name='2× 超分',exact=True)).to_be_visible(timeout=10000)
    expect(card).not_to_contain_text('超分中')
    assert len(starts)==(0 if receipt=='saved' else 1)
    if starts:
        assert starts[0]['filename']=='source.mp4'
    assert queries
    saved=page.evaluate("JSON.parse(localStorage.getItem('minimax-upscale-records'))[0]")
    assert saved['status']=='done' and saved['output']=='/outputs/source-2x.mp4'
    assert not errors and not dialogs


def test_refresh_keeps_task_receipt_and_resumes_polling(studio):
    page,base,data,errors,dialogs=install(studio)
    data['jobs']=[{'id':'refresh-source','status':'done','created_at':1000,'mode':'keyframes',
                   'output':'/outputs/source.mp4','prompt':'a cat','duration':5,'steps':8}]
    starts=[]
    state={'done':False}
    def upscale(route):
        if urlparse(route.request.url).path=='/api/upscale':
            starts.append(route.request.post_data_json)
            return route.fulfill(json={'task_id':'persistent-task','status':'running'})
        return route.fulfill(json={'status':'done','name':'source-2x.mp4','output':'/outputs/source-2x.mp4'}
                             if state['done'] else {'status':'running'})
    page.route('**/api/upscale**',upscale)
    page.locator('.dock [data-target="workbench"]').click()
    card=page.locator('.task-card[data-job-id="refresh-source"]')
    card.get_by_role('button',name='生成超分',exact=True).click()
    page.wait_for_function("JSON.parse(localStorage.getItem('minimax-upscale-records'))[0].taskId==='persistent-task'")
    state['done']=True
    page.reload()
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="workbench"]').click()
    expect(card.get_by_role('button',name='2× 超分',exact=True)).to_be_visible(timeout=10000)
    assert len(starts)==1
    assert not errors and not dialogs


def test_background_auto_upscale_updates_completed_card_without_new_submission(studio):
    page,base,data,errors,dialogs=install(studio)
    row={'id':'auto-upscale','created_at':1000,'status':'running','mode':'keyframes','duration':1,'reference_videos':[]}
    data['jobs']=[row]
    page.route('**/api/jobs', lambda route:route.fulfill(json={'items':[row] if row['status']=='running' else []}))
    movie=(ROOT/'tests/fixtures/mock-upstream-video.mp4').read_bytes()
    page.route('**/outputs/*.mp4', lambda route:route.fulfill(body=movie,content_type='video/mp4'))
    starts=[]
    page.route('**/api/upscale', lambda route:(starts.append(route.request.post_data_json),route.fulfill(status=409)))
    page.locator('.dock [data-target="workbench"]').click()
    card=page.locator('.task-card[data-job-id="auto-upscale"]')
    expect(card).to_contain_text('生成中')
    row.update(status='done',output='/outputs/original.mp4',upscale={'status':'running'})
    page.locator('.refresh-tasks').click()
    expect(card).to_contain_text('自动超分中…')
    expect(card.get_by_role('button',name='原片',exact=True)).to_be_enabled()

    row['upscale']={'status':'done','output':'/outputs/original-dlss5-4x.mp4'}
    upscaled=card.get_by_role('button',name='DLSS 5 4× 超分',exact=True)
    expect(upscaled).to_be_visible(timeout=10000)
    upscaled.click()
    expect(page.locator('.preview-media')).to_have_attribute('src',base+row['upscale']['output'])
    card.dblclick()
    expect(page.locator('#videoCompareSource')).to_have_attribute('src',base+row['output'])
    expect(page.locator('#videoCompareResult')).to_have_attribute('src',base+row['upscale']['output'])
    assert not starts and not errors and not dialogs

def test_cleaned_cloud_clip_keeps_its_task_number(studio):
    page,base,data,errors,dialogs=install(studio)
    task='retained-original-0001'
    data['jobs']=[{'id':task,'status':'done','created_at':1000,'mode':'keyframes','output':'/outputs/receipt.mp4',
                   'output_available':False,'received_local':True}]
    upscale={'id':'retained-upscale-0002','kind':'upscale','status':'done','created_at':1001,
             'received_local':True,'output_available':False,'output':'/outputs/receipt-2x.mp4'}
    page.route('**/api/video-upscale-tasks',lambda route:route.fulfill(json={'items':[upscale]}))
    page.locator('.dock [data-target="workbench"]').click()
    card=page.locator(f'.task-card[data-job-id="{task}"]')
    expect(card).to_contain_text('已取回本地')
    expect(card).to_contain_text(task)
    expect(card.get_by_role('button',name='原片')).to_have_count(0)
    expect(card).to_contain_text('超分成片已取回本地')
    expect(page.locator('.task-list .task-card')).to_have_count(1)
    expect(card.get_by_role('button',name='2× 超分',exact=True)).to_have_count(0)
    assert not errors and not dialogs


def test_shared_upscale_status_updates_the_source_card(studio):
    page,base,data,errors,dialogs=install(studio)
    work_id='7a134a7987034c788947732953bd9b75b'
    data['jobs']=[
        {'id':'source','status':'done','created_at':1000,'filename':'original.mp4',
         'output':f'/api/lan/works/{work_id}/file','duration':5},
        {'id':'other','status':'done','created_at':1001,'output':'/outputs/another.mp4','duration':4},
    ]
    row={'id':'server-upscale','kind':'upscale','status':'queued','created_at':1002,
         'source_work_id':work_id,'filename':'another.mp4'}
    page.route('**/api/video-upscale-tasks',lambda route:route.fulfill(json={'items':[row]}))
    movie=(ROOT/'tests/fixtures/mock-upstream-video.mp4').read_bytes()
    page.route('**/outputs/*.mp4',lambda route:route.fulfill(body=movie,content_type='video/mp4'))
    page.locator('.dock [data-target="workbench"]').click()
    card=page.locator('.task-card[data-job-id="source"]')
    expect(card).to_contain_text('超分排队中…')
    expect(page.locator('.task-card[data-job-id="other"]')).not_to_contain_text('超分排队中')
    expect(page.locator('.task-list .task-card')).to_have_count(2)

    row.update(status='running')
    expect(card).to_contain_text('超分中…',timeout=10000)
    row.update(status='done',output='/outputs/original-2x.mp4')
    variant=card.get_by_role('button',name='2× 超分',exact=True)
    expect(variant).to_be_visible(timeout=10000)
    expect(page.locator('.task-list .task-card')).to_have_count(2)
    variant.click()
    expect(page.locator('.preview-media')).to_have_attribute('src',base+row['output'])
    assert not errors and not dialogs

def test_worker_upscale_card_waits_for_local_receipt(studio):
    page,base,data,errors,dialogs=install(studio)
    state = {'items':[{'id':'worker-return','kind':'upscale-execution','filename':'原片.mp4',
                       'created_at':1000,'status':'running'}]}
    page.route('**/api/lan/local/upscale-executions',lambda route:route.fulfill(json=state))
    data['jobs']=[{'id':'file:lan-upscale-input-'+'a'*64+'.mp4','status':'done','created_at':999}]
    page.locator('.dock [data-target="workbench"]').click()
    card=page.locator('.task-card[data-job-id="worker-return"]')
    page.locator('.refresh-tasks').click()
    expect(card).to_contain_text('正在超分')
    expect(card).to_contain_text('原片.mp4')
    expect(page.locator('.task-list .task-card')).to_have_count(1)
    state['items'][0]['status']='returning'
    expect(card).to_contain_text('待请求机取回',timeout=10000)
    state['items']=[]
    expect(card).to_have_count(0,timeout=10000)
    assert not errors and not dialogs


def test_saved_upscale_ack_retries_even_when_source_card_is_absent(studio):
    import json
    page,base,data,errors,dialogs=install(studio)
    record={'sourceId':'off-history','status':'done','nodeBase':base,'taskId':'delivery',
            'path':'C:/fixture/result.mp4','returnedOutput':'/api/upscale/delivery/received'}
    attempts=[]
    def ack(route):
        attempts.append(route.request.method)
        route.fulfill(status=503 if len(attempts)==1 else 200,json={})
    page.route('**/api/upscale/delivery/received',ack)
    page.add_init_script("localStorage.setItem('minimax-upscale-records', JSON.stringify(["+json.dumps(record)+"]))")
    page.reload()
    page.wait_for_function("document.querySelector('.refresh-tasks') !== null")
    page.locator('.dock [data-target="workbench"]').click()
    page.wait_for_function("JSON.parse(localStorage.getItem('minimax-upscale-records'))[0]?.returnedOutput === null",timeout=35000)
    assert attempts == ['DELETE','DELETE']
    expect(page.locator('.task-card[data-job-id="off-history"]')).to_have_count(0)
    assert not errors and not dialogs
