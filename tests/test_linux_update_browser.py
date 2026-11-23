"""共享Web的自动更新提示、暂缓、确认与重连，不启动正式服务。"""
from urllib.parse import urlparse

import pytest

from app.browser_workbench import DEFAULTS
from tests.test_image_studio_viewer_browser import expect

pytest_plugins=('tests.test_image_studio_viewer_browser',)


@pytest.fixture
def linux_page(studio):
    page,base,_,errors=studio
    state={'phase':'idle','currentVersion':'0.0.0','latestVersion':'0.1.0','message':'尚未检查更新',
           'settings':{'policy':'automatic'},'supported':True,'available':False,'downloaded':False}
    calls=[]

    def api(route):
        path=urlparse(route.request.url).path
        if path=='/api/workbench/bootstrap':
            return route.fulfill(json={'canManage':True,'providers':[],'settings':DEFAULTS,'version':'0.4.138',
                                       'serverUpdates':{'supported':True,'version':state['currentVersion']}})
        if path=='/api/server-updates/status':return route.fulfill(json=state)
        if path=='/api/server-updates/check':
            calls.append('check');state.update(phase='downloaded',message='更新已下载',downloaded=True,available=True)
            return route.fulfill(json=state)
        if path=='/api/server-updates/install':
            calls.append('install');state.update(phase='waiting',message='等待生成或上传任务结束',downloaded=True,available=True)
            return route.fulfill(json=state)
        if path=='/api/server-updates/settings':
            calls.append(route.request.post_data_json);state['settings']=route.request.post_data_json
            return route.fulfill(json=state['settings'])
        if path=='/api/config':return route.fulfill(json={'resolutions':['0.2MP 16:9 - 608x352'],'defaults':{'steps':8,'duration':2}})
        if path=='/api/status':return route.fulfill(json={'ready':True,'h3_nodes':{'ok':True,'missing':[]},'queue':{}})
        return route.fulfill(json={'items':[],'total':0,'jobs':[],'ready':True})

    page.route('**/api/**',api)
    yield page,base,state,calls
    assert not errors,errors


def test_manual_check_requires_modal_confirmation_and_reconnects(linux_page):
    page,base,state,calls=linux_page;state['settings']['policy']='manual'
    page.goto(base)
    expect(page.locator('.title-update-check')).to_be_visible()
    page.locator('.title-update-check').click()
    dialog=page.get_by_role('dialog',name='发现新版本')
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text('0.0.0 → 0.1.0')
    assert calls==['check']
    dialog.get_by_role('button',name='立即更新').click()
    expect(dialog).not_to_be_visible()
    expect(page.locator('.title-update-check')).to_have_attribute('title','等待生成或上传任务结束')
    assert calls==['check','install']
    state.update(phase='complete',currentVersion='0.1.0',message='已更新',available=False,downloaded=False)
    page.wait_for_function("document.querySelector('.update-version')?.textContent.includes('当前版本 0.1.0')",timeout=15000)


def test_automatic_detection_defer_survives_reload_and_manual_check_reopens(linux_page):
    page,base,state,calls=linux_page
    state.update(phase='downloaded',message='更新已下载',downloaded=True,available=True)
    page.goto(base)
    dialog=page.get_by_role('dialog',name='发现新版本')
    expect(dialog).to_be_visible()
    dialog.get_by_role('button',name='下次更新').click()
    expect(dialog).not_to_be_visible()
    assert not calls
    page.reload()
    expect(page.locator('.update-version')).to_contain_text('最新版本 0.1.0')
    expect(dialog).not_to_be_visible()
    page.locator('.title-update-check').click()
    expect(dialog).to_be_visible()
    assert not calls
    dialog.get_by_role('button',name='立即更新').click()
    assert calls==['install']
    expect(dialog).not_to_be_visible()


def test_escape_defers_but_newer_version_still_prompts(linux_page):
    page,base,state,calls=linux_page
    state.update(phase='downloaded',message='更新已下载',downloaded=True,available=True)
    page.goto(base)
    dialog=page.get_by_role('dialog',name='发现新版本')
    expect(dialog).to_be_visible();page.keyboard.press('Escape')
    expect(dialog).not_to_be_visible()
    state['latestVersion']='0.2.0';page.reload()
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text('0.2.0')
    assert not calls
