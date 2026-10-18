"""正式共享Web入口的左上角检查更新与重连刷新，不启动后台服务。"""
from urllib.parse import urlparse

from app.browser_workbench import DEFAULTS
from tests.test_image_studio_viewer_browser import expect

pytest_plugins=('tests.test_image_studio_viewer_browser',)


def test_linux_title_button_checks_and_updates_without_extra_dialog(studio):
    page,base,_,errors=studio
    state={'phase':'idle','currentVersion':'0.0.0','latestVersion':'0.1.0','message':'尚未检查更新',
           'settings':{'policy':'manual'},'supported':True}
    calls=[]

    def api(route):
        path=urlparse(route.request.url).path
        if path=='/api/workbench/bootstrap':
            return route.fulfill(json={'canManage':True,'providers':[],'settings':DEFAULTS,'version':'0.4.138',
                                       'serverUpdates':{'supported':True,'version':state['currentVersion']}})
        if path=='/api/server-updates/status':return route.fulfill(json=state)
        if path=='/api/server-updates/check':
            calls.append('check');state.update(phase='waiting',message='更新已就绪，等待生成或上传任务结束',downloaded=True,available=True)
            return route.fulfill(json=state)
        if path=='/api/server-updates/settings':
            calls.append(route.request.post_data_json);state['settings']=route.request.post_data_json
            return route.fulfill(json=state['settings'])
        if path=='/api/config':return route.fulfill(json={'resolutions':['0.2MP 16:9 - 608x352'],'defaults':{'steps':8,'duration':2}})
        if path=='/api/status':return route.fulfill(json={'ready':True,'h3_nodes':{'ok':True,'missing':[]},'queue':{}})
        return route.fulfill(json={'items':[],'total':0,'jobs':[],'ready':True})

    page.route('**/api/**',api);page.goto(base)
    expect(page.locator('.title-update-check')).to_be_visible()
    page.locator('.title-update-check').click()
    expect(page.locator('.title-update-check')).to_have_attribute('title','更新已就绪，等待生成或上传任务结束')
    assert calls==['check']
    assert not page.locator('.workbench-update-modal').count()
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="app"]').click()
    # 当前设置分组由主界面管理；直接验证更新面板内容与按钮，不依赖选项卡文案。
    assert 'Linux 当前版本 0.0.0' in page.locator('.update-version').text_content()
    state.update(phase='complete',currentVersion='0.1.0',message='已更新',available=False,downloaded=False)
    page.wait_for_function("document.querySelector('.update-version')?.textContent.includes('当前版本 0.1.0')",timeout=15000)
    assert not errors,errors

