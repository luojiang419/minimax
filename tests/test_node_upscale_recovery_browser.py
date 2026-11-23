"""超分在网页刷新后恢复回执；后台已完成时不再永久显示处理中。"""
from urllib.parse import urlparse

import pytest

from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect

pytest_plugins=('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('receipt',['legacy','saved','server-restarted'])
def test_page_recovers_node_upscale_without_repeating_completed_inference(studio,receipt):
    page,base,data,errors,dialogs=install(studio)
    data['jobs']=[{'id':'upscale-source','status':'done','created_at':1000,'mode':'keyframes',
                   'output':'/outputs/source.mp4','prompt':'a cat','duration':5,'steps':8}]
    record={'sourceId':'upscale-source','status':'running','createdAt':1000}
    if receipt!='legacy':
        record.update(taskId='old-receipt',nodeBase=base,sourceFilename='source.mp4')
    page.evaluate("record => localStorage.setItem('minimax-upscale-records',JSON.stringify([record]))",record)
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
    card.get_by_role('button',name='生成 2× 超分',exact=True).click()
    page.wait_for_function("JSON.parse(localStorage.getItem('minimax-upscale-records'))[0].taskId==='persistent-task'")
    state['done']=True
    page.reload()
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="workbench"]').click()
    expect(card.get_by_role('button',name='2× 超分',exact=True)).to_be_visible(timeout=10000)
    assert len(starts)==1
    assert not errors and not dialogs
