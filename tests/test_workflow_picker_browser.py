"""真实列表的悬停简介、独立教程、统一图片入口及持久化提交回归。"""
import json
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect
from tests.test_shared_browser_workbench import install

pytest_plugins=('tests.test_image_studio_viewer_browser',)
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'.tmp/workflow-picker-validation'


def catalog(kind):
    from app.workflow_labels import localize_catalog
    data=json.loads((ROOT/'scripts/workflow-model-catalog.json').read_text(encoding='utf-8'))
    # 用例不依赖用户是否另外安装这些作者预设，只隔离生成资源的就绪状态。
    for id,family,type,steps,recipe,route in [
        ('krea-v5','Krea2','图片',8,'krea-v5',None),
        ('moss-moody-hd','MOSS','图片',16,'moss-hd',None),
        ('minimax-image-default','MiniMaxImage','图片',6,None,None),
        ('slop-director','H3','视频',25,None,'FL2VA'),
        ('h3-ref-turbo4-flow','H3','视频',4,None,'REF2VA'),
    ]:
        if not any(row['id']==id for row in data['presets']):
            data['presets'].append({'id':id,'name':id,'family':family,'type':type,'steps':steps,'recipe':recipe,'route':route,'supported':True})
    rows=localize_catalog(data)['presets']
    from app.workflow_recipes import specification
    result=[]
    for row in rows:
        if row['type']!=kind:continue
        row={**row,'ready':row['id']!='slop-director'}
        if row.get('recipe'):
            try:limits=specification(row['recipe'])
            except ValueError:limits={'min_references':0,'max_references':3 if row['family']=='Krea2' else 0}
            row.update({key:limits[key] for key in ('min_references','max_references')})
        result.append(row)
    return result


@pytest.mark.parametrize('desktop',[False,True],ids=['web','desktop'])
def test_single_image_picker_help_and_submission_preserve_workflow(studio,desktop):
    page,base,data,errors=studio
    page.emulate_media(reduced_motion='reduce')
    rows=catalog('图片')
    page.route('**/api/image-studio/workflows',lambda route:route.fulfill(json={'defaults':{'图片':'qwen-default'},'workflows':rows}))
    page.goto(base+('/desktop/image-studio/index.html' if desktop else '/image-studio/'))
    expect(page.locator('select#imageModel')).to_have_count(0)
    expect(page.locator('.composer-head-actions .workflow-picker')).to_have_count(1)
    trigger=page.get_by_role('button',name='图片生成工作流',exact=True)
    trigger.click()
    menu=page.get_by_role('dialog',name='选择图片生成工作流',exact=True)
    row=menu.locator('[data-workflow-value="krea-v5"]')
    row.hover()
    expect(page.get_by_role('tooltip')).to_contain_text('分阶段生成')
    before=page.locator('#imageWorkflow').input_value()
    row.get_by_role('button',name='双阶段细节增强（Krea2 V5）使用说明',exact=True).click()
    tutorial=page.get_by_role('dialog',name='双阶段细节增强（Krea2 V5）使用教程',exact=True)
    expect(tutorial).to_contain_text('准备素材')
    expect(tutorial).to_contain_text('三步上手')
    expect(tutorial).to_contain_text('生成示例')
    expect(tutorial.locator('.workflow-guide-diagram')).to_be_visible()
    case=tutorial.locator('.workflow-guide-cases img');case.scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('.workflow-guide-cases img')?.naturalWidth>0")
    expect(tutorial.get_by_role('link',name='Krea2 官方模型与案例 ↗')).to_have_attribute('href','https://huggingface.co/krea/Krea-2-Turbo')
    assert page.locator('#imageWorkflow').input_value()==before
    OUT.mkdir(parents=True,exist_ok=True)
    tutorial.screenshot(path=str(OUT/f'{"desktop" if desktop else "web"}-tutorial.png'))
    tutorial.get_by_role('button',name='知道了',exact=True).click()
    trigger.click()
    menu.locator('[data-workflow-value="krea-v5"] .workflow-picker-choice').click()
    expect(page.locator('#imageModel')).to_have_value('krea2')
    expect(page.locator('#referenceCount')).to_have_text('0 / 3')
    page.locator('#steps').fill('18')
    page.locator('#prompt-editor').fill('一间有自然窗光的咖啡馆，细腻木纹和布料质感')
    page.reload()
    expect(page.locator('#imageWorkflow')).to_have_value('krea-v5')
    expect(page.locator('#steps')).to_have_value('18')
    page.locator('#generate').click()
    expect(page.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][-1]['workflow_id']=='krea-v5'
    assert data['submitted'][-1]['model']=='krea2'
    assert data['submitted'][-1]['steps']==18
    # 同一入口切换家族，自动更新隐藏协议字段和固定步数。
    trigger.click();menu.locator('[data-workflow-value="minimax-image-default"] .workflow-picker-choice').click()
    expect(page.locator('#imageModel')).to_have_value('minimax-image')
    expect(page.locator('#steps')).to_have_value('6')
    expect(page.locator('#steps')).to_be_disabled()
    trigger.click();menu.locator('[data-workflow-value="qwen-default"] .workflow-picker-choice').click()
    expect(page.locator('#imageModel')).to_have_value('qwen-image-2.1')
    expect(page.locator('#steps')).to_be_enabled()
    page.set_viewport_size({'width':390,'height':844})
    expect(trigger).to_be_visible()
    trigger.click();menu.locator('[data-workflow-value="moss-moody-hd"] .workflow-help-button').click()
    mobile=page.get_by_role('dialog',name='多阶段高清细化（MOSS）使用教程',exact=True)
    expect(mobile).to_contain_text('最终尺寸跟随页面选择')
    expect(mobile).to_be_visible()
    mobile.locator('.workflow-guide-cases img').scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('.workflow-guide-cases img')?.naturalWidth>0")
    assert mobile.evaluate('el=>el.scrollWidth<=el.clientWidth')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.screenshot(path=str(OUT/f'{"desktop" if desktop else "web"}-tutorial-mobile.png'))
    assert not errors,errors


def test_video_hover_and_unavailable_workflow_help_do_not_select(studio):
    page,_,_,errors,_=install(studio)
    rows=catalog('视频')
    page.route('**/api/workflows',lambda route:route.fulfill(json={'defaults':{'视频':''},'workflows':rows}))
    page.reload()
    trigger=page.get_by_role('button',name='视频生成工作流',exact=True)
    native=page.locator('.video-workflow-select')
    expect(native.locator('option[value="slop-director"]')).to_have_count(1)
    before=native.input_value()
    page.locator('.dock [data-target="workbench"]').click()
    trigger.click()
    menu=page.get_by_role('dialog',name='选择视频生成工作流',exact=True)
    row=menu.locator('[data-workflow-value="slop-director"]')
    expect(row.locator('.workflow-picker-choice')).to_be_enabled()
    expect(row.locator('.workflow-picker-choice')).to_contain_text('自动补齐')
    row.hover()
    expect(page.get_by_role('tooltip')).to_contain_text('胸部弹动')
    row.get_by_role('button',name='胸部弹动增强（Slop）使用说明',exact=True).click()
    tutorial=page.get_by_role('dialog',name='胸部弹动增强（Slop）使用教程',exact=True)
    expect(tutorial).to_contain_text('缺少资源')
    expect(tutorial).to_contain_text('多参考效果未作保证')
    tutorial.locator('.workflow-guide-cases img').scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('.workflow-guide-cases img')?.naturalWidth>0")
    assert native.input_value()==before
    tutorial.get_by_role('button',name='知道了',exact=True).click()
    trigger.focus();page.keyboard.press('ArrowDown')
    expect(menu).to_be_visible()
    page.keyboard.press('Escape');expect(menu).to_be_hidden()
    trigger.click();menu.locator('[data-workflow-value="h3-ref-turbo4-flow"] .workflow-picker-choice').click()
    expect(native).to_have_value('h3-ref-turbo4-flow')
    expect(page.locator('.steps-input')).to_have_value('4')
    assert not errors,errors


@pytest.mark.parametrize('source', ['web', 'desktop'])
def test_missing_video_workflow_can_be_selected_and_submitted_without_model_management(studio, source):
    from urllib.parse import urlsplit
    page, _, data, errors, dialogs = install(studio)
    if source == 'desktop':
        def desktop_asset(route):
            name = urlsplit(route.request.url).path.split('/assets/studio/', 1)[1]
            file = ROOT/'desktop-workbench/src'/name
            if file.is_file():
                route.fulfill(body=file.read_bytes(), content_type='text/css' if file.suffix == '.css' else 'text/javascript')
            else:
                route.fallback()
        page.route('**/assets/studio/**', desktop_asset)
    rows=catalog('视频')
    unsupported={'id':'unsupported-video','name':'待适配工作流','type':'视频','family':'H3','ready':False,'supported':False,'steps':12}
    page.route('**/api/workflows', lambda r:r.fulfill(json={'defaults':{'视频':''},'workflows':[*rows,unsupported]}))
    page.reload()
    expect(page.locator('.video-workflow-select option[value="slop-director"]')).to_have_count(1)
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.creation-head [data-work-mode="keyframes"]').click()
    trigger=page.get_by_role('button',name='视频生成工作流',exact=True)
    expect(trigger).to_contain_text('标准视频生成')
    assert page.locator('.canvas-parameter .workflow-help-button').count() == 0
    trigger.click()
    menu=page.get_by_role('dialog',name='选择视频生成工作流',exact=True)
    assert 'SageAttention' not in menu.inner_text() and '沿用原有' not in menu.inner_text()
    expect(menu.locator('[data-workflow-value="unsupported-video"] .workflow-picker-choice')).to_be_disabled()
    choice=menu.locator('[data-workflow-value="slop-director"] .workflow-picker-choice')
    expect(choice).to_be_enabled()
    expect(choice).to_contain_text('自动补齐')
    choice.click()
    expect(page.locator('.video-workflow-select')).to_have_value('slop-director')
    page.locator('.prompt-editor-wrap .reference-editor').fill('一位舞者在明亮的练习室里缓慢转身')
    with page.expect_response(lambda r:r.url.endswith('/api/generate-upload') and r.request.method=='POST'):
        page.locator('.generate').click()
    assert 'slop-director' in data['submitted'][-1]
    assert not any(name=='workflow_center' and args.get('request',{}).get('action')=='replenish' for name,args in data['commands'])
    assert not errors and not dialogs
    OUT.mkdir(exist_ok=True,parents=True)
    page.screenshot(path=str(OUT/f'{source}-missing-video-submitted.png'))
