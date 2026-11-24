"""启用助手时错误必须留在准备阶段，不能偷偷把原文提交GPU。"""
import pytest

from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect

pytest_plugins=('tests.test_image_studio_viewer_browser',)
H3='integrated_multimodal_description:\n[Shot 1] A cat sits by a window.\noverall_soundscape:\nRoom tone.\nnon_diegetic_music:\nN/A'


def setup(studio):
    page,base,data,errors,dialogs=install(studio)
    data['providers']=[{'id':'saved','name':'测试助手','baseUrl':base,'defaultModel':'vision',
                        'serverManaged':True,'enabled':True}]
    page.reload()
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('[data-work-mode="keyframes"]').click()
    page.locator('#creation-prompt-editor').fill('一只猫坐在窗边')
    return page,data,errors,dialogs


@pytest.mark.parametrize('failure',['passthrough','disabled','http'])
def test_enabled_assistant_failure_stops_submission_and_retry_recovers(studio,failure):
    page,data,errors,dialogs=setup(studio)
    calls=[]
    def optimize(route):
        calls.append(route.request.post_data_json)
        if len(calls)>1:
            return route.fulfill(json={'prompt':H3,'plan':{'verified':True},'optimizer':{'source':'assistant'}})
        if failure=='http':
            return route.fulfill(status=400,json={'detail':'模型响应超时'})
        return route.fulfill(json={'prompt':'一只猫坐在窗边','plan':{},
            'optimizer':{'source':failure,'warning':'供应商不支持图片或质检失败'}})
    page.route('**/api/workbench/command/optimize_server_prompt',optimize)
    page.locator('.generate').click()
    expect(page.locator('.preview-message')).to_contain_text('AI 助手优化失败')
    assert not data['submitted']
    assert len(calls)==1
    assert calls[0]['request']['providerId']=='saved'
    expect(page.locator('.preview-message')).to_contain_text('模型响应超时' if failure=='http' else '供应商不支持图片或质检失败')
    expect(page.locator('.work-prompt')).to_have_value('一只猫坐在窗边')
    page.reload()
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.task-card').first.click()
    expect(page.locator('.preview-message')).to_contain_text('AI 助手优化失败')
    assert not data['submitted']
    page.locator('.generate').click()
    expect(page.locator('.task-list')).to_contain_text('browser-')
    assert len(data['submitted'])==1 and len(calls)==2
    assert H3 in data['submitted'][0].replace('\r\n','\n')
    assert not errors and not dialogs


def test_explicit_disabled_assistant_still_submits_original(studio):
    page,data,errors,dialogs=setup(studio)
    data['assistant_enabled']=False
    page.reload()
    expect(page.locator('.assistant-master-toggle')).to_have_attribute('aria-checked','false')
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="workbench"]').click()
    # 本用例验证关闭助手后的提交，不依赖刷新前的防抖草稿写入。
    page.locator('#creation-prompt-editor').fill('一只猫坐在窗边')
    page.locator('.generate').click()
    expect(page.locator('.task-list')).to_contain_text('browser-')
    assert len(data['submitted'])==1
    assert '一只猫坐在窗边' in data['submitted'][0]
    assert not any(name=='optimize_server_prompt' for name,_ in data['commands'])
    assert not errors and not dialogs


def test_assistant_output_is_submitted_without_frontend_quality_check(studio):
    page,data,errors,dialogs=setup(studio)
    output='Free-form model output with no H3 fields. The camera pans right.'
    page.route('**/api/workbench/command/optimize_server_prompt',lambda route:route.fulfill(
        json={'prompt':output,'plan':{},'optimizer':{'source':'assistant'}}))
    page.locator('.generate').click()
    expect(page.locator('.task-list')).to_contain_text('browser-')
    assert len(data['submitted'])==1 and output in data['submitted'][0]
    assert not errors and not dialogs


def test_task_prompt_view_shows_actual_input_separately_from_original_brief(studio):
    page,data,errors,dialogs=setup(studio)
    data['jobs']=[{'id':'optimized-task','status':'queued','created_at':1000,'mode':'keyframes',
                  'prompt':H3,'user_brief':'一只猫坐在窗边','prompt_plan':{'story_goal':'cat'},
                  'duration':5,'steps':8}]
    page.locator('.refresh-tasks').click()
    page.get_by_role('button',name='打开任务 optimize 的菜单').click()
    page.get_by_role('menuitem',name='查看生成提示词',exact=True).click()
    expect(page.locator('.prompt-modal')).to_have_class('modal-layer prompt-modal open')
    expect(page.locator('.prompt-dialog h2')).to_have_text('实际生成提示词')
    expect(page.locator('.prompt-dialog p')).to_have_text(H3)
    expect(page.locator('.work-prompt')).to_have_value('一只猫坐在窗边')
    assert not errors and not dialogs
