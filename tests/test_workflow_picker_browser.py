"""真实列表无悬浮介绍、独立问号教程、统一图片入口及持久化提交回归。"""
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
    row.locator('.workflow-picker-choice').focus()
    expect(page.get_by_role('tooltip')).to_have_count(0)
    expect(trigger).not_to_have_attribute('title')
    expect(menu).not_to_contain_text('悬停')
    OUT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(OUT/f'{"desktop" if desktop else "web"}-image-menu.png'))
    before=page.locator('#imageWorkflow').input_value()
    row.get_by_role('button',name='双阶段细节增强（Krea2 V9.1 · V5 工作流）使用说明',exact=True).click()
    tutorial=page.get_by_role('dialog',name='双阶段细节增强（Krea2 V9.1 · V5 工作流）使用教程',exact=True)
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


@pytest.mark.parametrize('desktop',[False,True],ids=['web','desktop'])
def test_missing_image_workflow_is_selectable_and_submits_with_progress(studio,desktop):
    page,base,data,errors=studio
    rows=catalog('图片')
    for row in rows:
        row['ready']=False
    rows.append({'id':'unsupported-image','name':'尚未接入','type':'图片','family':'Krea2','supported':False,'ready':False})
    page.route('**/api/image-studio/workflows',lambda route:route.fulfill(json={'defaults':{'图片':'qwen-default'},'workflows':rows}))
    page.goto(base+('/desktop/image-studio/index.html' if desktop else '/image-studio/'))
    trigger=page.get_by_role('button',name='图片生成工作流',exact=True)
    trigger.click()
    menu=page.get_by_role('dialog',name='选择图片生成工作流',exact=True)
    expect(menu.locator('[data-workflow-value=""] .workflow-picker-choice')).to_be_enabled()
    expect(menu.locator('[data-workflow-value="unsupported-image"] .workflow-picker-choice')).to_be_disabled()
    for row in rows:
        if row['supported']:
            expect(menu.locator(f'[data-workflow-value="{row["id"]}"] .workflow-picker-choice')).to_be_enabled()
    selected=menu.locator('[data-workflow-value="krea-v5"]')
    expect(selected.locator('.workflow-picker-choice')).to_contain_text('自动补齐')
    selected.locator('.workflow-help-button').click()
    tutorial=page.get_by_role('dialog',name='双阶段细节增强（Krea2 V9.1 · V5 工作流）使用教程',exact=True)
    expect(tutorial).to_contain_text('自动下载并校验')
    tutorial.get_by_role('button',name='知道了',exact=True).click()
    trigger.click()
    menu.locator('[data-workflow-value="krea-v5"] .workflow-picker-choice').click()
    page.locator('#prompt-editor').fill('自然窗光下的茶杯')
    page.locator('#steps').fill('12')
    page.locator('#generate').click()
    expect(page.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][-1]['workflow_id']=='krea-v5'
    assert data['submitted'][-1]['steps']==12
    data['jobs'][0].update(status='running',phase='dependencies',dependency_progress=37,
                           message='正在自动下载工作流资源（0/2）：Krea2')
    page.locator('#refresh').click()
    expect(page.locator('#progressValue')).to_contain_text('37%')
    expect(page.locator('#progressText')).to_contain_text('自动下载')
    OUT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(OUT/f'{"desktop" if desktop else "web"}-image-auto-prepare.png'))
    page.reload()
    expect(page.locator('#imageWorkflow')).to_have_value('krea-v5')
    expect(page.locator('#steps')).to_have_value('12')
    assert not errors,errors


def test_bundled_image_workflows_and_start_prompt_without_backend(studio):
    page,base,data,errors=studio
    stopped={'value':True,'starts':0}

    def status(route):
        route.fulfill(json={'backend_start':{'manually_stopped':stopped['value']}})

    def start(route):
        assert route.request.method=='POST'
        stopped.update(value=False, starts=stopped['starts']+1)
        route.fulfill(json={'ok':True})

    page.route('**/api/status',status)
    page.route('**/api/comfy/start',start)
    page.route('**/api/image-studio/workflows',lambda route:route.abort('connectionrefused') if stopped['value'] else
               route.fulfill(json={'defaults':{'图片':''},'workflows':catalog('图片')}))
    page.goto(base+'/image-studio/')
    page.get_by_role('button',name='图片生成工作流',exact=True).click()
    menu=page.get_by_role('dialog',name='选择图片生成工作流',exact=True)
    expect(menu.locator('[data-workflow-value="minimax-image-default"]')).to_be_visible()
    expect(menu.locator('[data-workflow-value="zit-i2i"]')).to_be_hidden()
    menu.get_by_role('button',name='可选工作流',exact=True).click()
    assert set(menu.locator('[data-workflow-value]').evaluate_all('rows=>rows.map(row=>row.dataset.workflowValue)')) == {'',*(row['id'] for row in catalog('图片'))}
    menu.locator('[data-workflow-value="zit-i2i"] .workflow-picker-choice').click()
    page.locator('#prompt-editor').fill('保留同一份图片草稿')
    page.locator('#steps').fill('15')
    page.locator('#generate').click()
    dialog=page.get_by_role('dialog',name='生成服务未启动')
    dialog.get_by_role('button',name='启动生成服务',exact=True).click()
    expect(dialog).to_have_count(0)
    assert stopped['starts']==1 and not data['submitted']
    expect(page.locator('#imageWorkflow')).to_have_value('zit-i2i')
    expect(page.locator('#steps')).to_have_value('15')
    page.locator('#generate').click()
    expect(page.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][-1]['workflow_id']=='zit-i2i'
    assert data['submitted'][-1]['steps']==15
    assert not errors,errors


def test_video_without_hover_intro_and_unavailable_workflow_help_do_not_select(studio):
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
    row.locator('.workflow-picker-choice').focus()
    expect(page.get_by_role('tooltip')).to_have_count(0)
    expect(trigger).not_to_have_attribute('title')
    expect(menu).not_to_contain_text('悬停')
    OUT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(OUT/'video-menu.png'))
    row.get_by_role('button',name='胸部弹动增强（Slop）使用说明',exact=True).click()
    tutorial=page.get_by_role('dialog',name='胸部弹动增强（Slop）使用教程',exact=True)
    expect(tutorial).to_contain_text('缺少资源')
    expect(tutorial).to_contain_text('多参考效果未作保证')
    expect(tutorial.locator('.workflow-guide-cases img')).to_have_count(0)
    expect(tutorial.locator('.workflow-guide-demo')).to_contain_text('作者原版案例')
    assert native.input_value()==before
    tutorial.get_by_role('button',name='知道了',exact=True).click()
    trigger.focus();page.keyboard.press('ArrowDown')
    expect(menu).to_be_visible()
    page.keyboard.press('Escape');expect(menu).to_be_hidden()
    trigger.click();menu.locator('[data-workflow-value="h3-ref-turbo4-flow"] .workflow-picker-choice').click()
    expect(native).to_have_value('h3-ref-turbo4-flow')
    expect(page.locator('.steps-input')).to_have_value('4')
    assert not errors,errors


@pytest.mark.parametrize('source',['web','desktop'])
@pytest.mark.parametrize(('id','author','version','url'),[
    ('mystic-fl-flow','alcaitiff','V5 · FL2VA','https://civitai.com/models/2856467?modelVersionId=3416478'),
    ('mystic-ref-flow','alcaitiff','V5 · REF2VA','https://civitai.com/models/2856467?modelVersionId=3416478'),
    ('slop-director','bhopping','3250381 · epoch 5','https://civitai.com/models/2876282?modelVersionId=3250381'),
])
def test_author_examples_use_versioned_sources_without_generic_prefill(studio,source,id,author,version,url):
    page,base,data,errors,_=install(studio)
    page.route('**/api/workflows',lambda r:r.fulfill(json={'defaults':{'视频':''},'workflows':catalog('视频')}))
    if source=='desktop':
        from urllib.parse import urlsplit
        def desktop_asset(route):
            name=urlsplit(route.request.url).path.split('/assets/studio/',1)[1]
            file=ROOT/'desktop-workbench/src'/name
            if file.is_file():route.fulfill(body=file.read_bytes(),content_type='text/css' if file.suffix=='.css' else 'text/javascript')
            else:route.fallback()
        page.route('**/assets/studio/**',desktop_asset)
    page.reload()
    native=page.locator('.video-workflow-select')
    native.locator(f'option[value="{id}"]').wait_for(state='attached')
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.prompt-editor-wrap .reference-editor').fill('保留我的原始需求')
    before=(native.input_value(),page.locator('.work-prompt').input_value())
    page.get_by_role('button',name='视频生成工作流',exact=True).click()
    page.locator(f'.workflow-picker-menu [data-workflow-value="{id}"] .workflow-help-button').click()
    tutorial=page.locator('.workflow-guide-dialog')
    demo=tutorial.locator('.workflow-guide-demo')
    expect(demo).to_contain_text('作者原版案例')
    expect(demo).to_contain_text(author)
    expect(demo).to_contain_text(version)
    expect(demo.get_by_role('link').first).to_have_attribute('href',url)
    expect(tutorial.get_by_role('button',name='使用示例素材',exact=True)).to_have_count(0)
    expect(tutorial.get_by_role('button',name='复制示例提示词',exact=True)).to_have_count(0)
    expect(tutorial.locator('img, .workflow-guide-example')).to_have_count(0)
    expect(demo).to_contain_text('暂不支持一键回填')
    if source=='desktop':
        page.evaluate("""() => {
            window.savedBrowser=window.MinimaxBrowser;delete window.MinimaxBrowser;
            const original=window.__TAURI__.core.invoke;
            window.__TAURI__.core.invoke=(name,args)=>{
                if(name==='open_external_url'){window.openedSource=args.url;return Promise.resolve();}
                return original(name,args);
            };
        }""")
        demo.get_by_role('link').first.click()
        page.wait_for_function('window.openedSource')
        assert page.evaluate('window.openedSource')==url
        expect(tutorial.get_by_role('status')).to_contain_text('系统默认浏览器')
        page.evaluate('window.MinimaxBrowser=window.savedBrowser')
    else:
        # 外站内容独立核验；此处只检验真实点击会产生带完整版本参数的新页。
        page.context.route(url,lambda r:r.fulfill(content_type='text/html',body='<title>Source navigation fixture</title>'))
        with page.expect_popup() as opened:demo.get_by_role('link').first.click()
        opened.value.wait_for_load_state()
        assert opened.value.url==url
        opened.value.close()
    assert (native.input_value(),page.locator('.work-prompt').input_value())==before
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert tutorial.evaluate('el => el.scrollWidth <= el.clientWidth')
    OUT.mkdir(parents=True,exist_ok=True)
    tutorial.screenshot(path=str(OUT/f'author-example-{source}-{id}.png'))
    tutorial.get_by_role('button',name='知道了',exact=True).click()
    assert not data['submitted'] and not errors,errors


def test_author_source_launch_failure_is_visible(studio):
    page,_,data,errors,_=install(studio)
    page.route('**/api/workflows',lambda r:r.fulfill(json={'defaults':{'视频':''},'workflows':catalog('视频')}))
    page.reload()
    page.locator('.video-workflow-select option[value="mystic-fl-flow"]').wait_for(state='attached')
    page.locator('.dock [data-target="workbench"]').click()
    page.get_by_role('button',name='视频生成工作流',exact=True).click()
    page.locator('.workflow-picker-menu [data-workflow-value="mystic-fl-flow"] .workflow-help-button').click()
    tutorial=page.locator('.workflow-guide-dialog')
    page.evaluate("""() => {
        delete window.MinimaxBrowser;
        const original=window.__TAURI__.core.invoke;
        window.__TAURI__.core.invoke=(name,args)=>name==='open_external_url'
            ?Promise.reject(new Error('默认浏览器不可用')):original(name,args);
    }""")
    tutorial.locator('.workflow-guide-demo').get_by_role('link').first.click()
    expect(tutorial.get_by_role('status')).to_contain_text('打开失败：默认浏览器不可用')
    assert not data['submitted'] and not errors,errors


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
    expect(menu.locator('[data-workflow-value="h3-default"]')).to_have_count(0)
    expect(menu.locator('[data-workflow-value=""] .workflow-picker-choice')).to_contain_text('默认：标准视频生成')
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
