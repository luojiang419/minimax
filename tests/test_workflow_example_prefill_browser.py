"""各教程案例可回填、撤销并提交；加载失败或取消不得覆盖原输入。"""
import io
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from tests.test_image_studio_viewer_browser import expect
from tests.test_shared_browser_workbench import install
from tests.test_workflow_picker_browser import catalog

pytest_plugins=('tests.test_image_studio_viewer_browser',)
ROOT=Path(__file__).resolve().parents[1]


def image_page(studio,desktop=False):
    page,base,data,errors=studio
    page.emulate_media(reduced_motion='reduce')
    page.route('**/api/image-studio/workflows',lambda r:r.fulfill(json={'defaults':{'图片':'qwen-default'},'workflows':catalog('图片')}))
    page.goto(base+('/desktop/image-studio/index.html' if desktop else '/image-studio/'))
    page.locator('#imageWorkflow option[value="qwen-default"]').wait_for(state='attached')
    return page,data,errors


def open_example(page,kind,id):
    page.get_by_role('button',name=f'{kind}生成工作流',exact=True).click()
    # 标准视频只保留默认入口，旧 h3-default 协议值对应的重复选项已隐藏。
    if kind=='视频' and id=='h3-default':id=''
    menu = page.locator('.workflow-picker-menu:visible')
    row = menu.locator(f'[data-workflow-value="{id}"]')
    if row.locator('xpath=ancestor::*[@hidden]').count():
        menu.get_by_role('button',name='可选工作流',exact=True).click()
    row.locator('.workflow-help-button').click()
    return page.locator('.workflow-guide-dialog')


def original_image_input(page):
    raw=io.BytesIO();Image.new('RGB',(128,128),'blue').save(raw,format='PNG')
    page.locator('#references').set_input_files({'name':'原有参考.png','mimeType':'image/png','buffer':raw.getvalue()})
    expect(page.locator('#referenceList .ref')).to_have_count(1)
    page.locator('#prompt-editor').fill('保留图1主体，使用我原来的构图')
    page.locator('#steps').fill('23');page.locator('#seed').fill('17');page.locator('#count').select_option('2');page.locator('#transparent').check()
    return page.locator('#prompt').input_value()


IMAGE_CASES=[
    ('qwen-default','qwen-image-2.1',2),('minimax-image-default','minimax-image',2),
    ('krea-simple','krea2',0),('krea-basic','krea2',0),('krea-v5','krea2',0),
    ('pro-simple','zimage',1),('real-simple','zimage',1),('zit-i2i','zimage',1),('zib-zit','zimage',1),
    ('moss-moody-minimal','moss',0),('moss-moody-hd','moss',0),
]


@pytest.mark.parametrize('desktop',[False,True],ids=['web','desktop'])
@pytest.mark.parametrize(('id','model','references'),IMAGE_CASES)
def test_image_examples_restore_inputs_and_submit_correct_workflow(studio,desktop,id,model,references):
    page,data,errors=image_page(studio,desktop)
    old_prompt=original_image_input(page)
    old_size=page.locator('#size').input_value()
    dialog=open_example(page,'图片',id)
    expect(dialog.locator('.workflow-guide-demo')).to_contain_text('案例演示')
    expect(dialog.locator('.workflow-example-materials img')).to_have_count(references)
    dialog.get_by_role('button',name='使用示例素材',exact=True).click()
    expect(dialog).to_have_count(0)
    expect(page.locator('#imageWorkflow')).to_have_value(id)
    expect(page.locator('#imageModel')).to_have_value(model)
    expect(page.locator('#referenceList .ref')).to_have_count(references)
    expect(page.locator('#seed')).to_have_value('2026111501')
    expect(page.locator('#count')).to_have_value('1')
    assert page.locator('#prompt').input_value() and not data['submitted']
    page.get_by_role('button',name='撤销示例回填',exact=True).click()
    expect(page.locator('#prompt')).to_have_value(old_prompt)
    expect(page.locator('#referenceList .ref')).to_have_count(1)
    expect(page.locator('#steps')).to_have_value('23');expect(page.locator('#seed')).to_have_value('17')
    expect(page.locator('#count')).to_have_value('2');expect(page.locator('#transparent')).to_be_checked()
    expect(page.locator('#size')).to_have_value(old_size)
    dialog=open_example(page,'图片',id);dialog.get_by_role('button',name='使用示例素材',exact=True).click()
    expect(dialog).to_have_count(0)
    page.locator('#generate').click()
    expect(page.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][-1]['workflow_id']==id and data['submitted'][-1]['model']==model
    assert len(data['submitted'][-1].get('image',[]))==references
    assert data['submitted'][-1]['seed']==2026111501 and data['submitted'][-1]['n']==1
    if id=='qwen-default' and not desktop:
        out=ROOT/'.tmp/workflow-picker-validation';out.mkdir(exist_ok=True,parents=True)
        page.locator('#form').screenshot(path=str(out/'example-image-prefilled.png'))
    assert not errors,errors


@pytest.mark.parametrize(('id','mode','pictures'),[
    ('h3-default','keyframes',1),('h3-ref-turbo4-flow','references',2),
])
def test_video_example_selects_mode_and_preserves_original_on_undo(studio,id,mode,pictures):
    page,_,data,errors,_=install(studio)
    rows=[{**row,'ready':True} for row in catalog('视频')]
    page.route('**/api/workflows',lambda r:r.fulfill(json={'defaults':{'视频':''},'workflows':rows}))
    page.reload();page.locator(f'.video-workflow-select option[value="{id}"]').wait_for(state='attached')
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.prompt-editor-wrap .reference-editor').fill('保留我的原始视频需求')
    page.locator('.steps-input').fill('29');page.locator('.seed-input').evaluate("el=>{el.value='17';el.dispatchEvent(new Event('input',{bubbles:true}));}")
    before=page.locator('.work-prompt').input_value()
    dialog=open_example(page,'视频',id)
    expect(dialog.locator('.workflow-example-materials img')).to_have_count(pictures)
    dialog.get_by_role('button',name='使用示例素材',exact=True).click()
    expect(dialog).to_have_count(0)
    expect(page.locator('.video-workflow-select')).to_have_value('' if id=='h3-default' else id)
    expect(page.locator(f'.creation-head [data-work-mode="{mode}"]')).to_have_class('active')
    expect(page.locator('.asset-grid .reference-asset')).to_have_count(pictures)
    expect(page.locator('.duration-input')).to_have_value('3')
    assert 'integrated_multimodal_description' in page.locator('.work-prompt').input_value() if mode=='keyframes' else 'subject_definitions' in page.locator('.work-prompt').input_value()
    assert not data['submitted']
    page.get_by_role('button',name='撤销示例回填',exact=True).click()
    expect(page.locator('.work-prompt')).to_have_value(before)
    expect(page.locator('.steps-input')).to_have_value('29');expect(page.locator('.seed-input')).to_have_value('17')
    dialog=open_example(page,'视频',id);dialog.get_by_role('button',name='使用示例素材',exact=True).click();expect(dialog).to_have_count(0)
    with page.expect_response(lambda response:response.request.method=='POST' and response.url.endswith(('/api/generate','/api/generate-upload'))):
        page.locator('.generate').click()
    expect(page.locator('.task-card')).to_have_count(1)
    if id=='h3-default':
        import re
        field=re.search(r'name="workflow_id"\r?\n\r?\n([^\r\n]*)',data['submitted'][-1])
        assert field and field.group(1)=='__legacy__'
    else:assert id in data['submitted'][-1]
    if mode=='references':assert data['submitted'][-1].count('name="reference_images"')==2
    elif pictures:assert 'name="first_frame"' in data['submitted'][-1]
    assert not errors,errors


def test_missing_example_material_does_not_change_image_input(studio):
    page,data,errors=image_page(studio)
    old=original_image_input(page)
    page.route('**/workflow-guide-assets/example-city.webp',lambda r:r.fulfill(status=404,body='missing'))
    dialog=open_example(page,'图片','qwen-default')
    dialog.get_by_role('button',name='使用示例素材',exact=True).click()
    expect(dialog.locator('.workflow-example-use-status')).to_contain_text('示例素材读取失败')
    expect(page.locator('#prompt')).to_have_value(old)
    expect(page.locator('#referenceList .ref')).to_have_count(1)
    expect(page.locator('#imageWorkflow')).to_have_value('')
    assert not data['submitted'] and not errors


@pytest.mark.parametrize('cancel',[False,True],ids=['input-changed','dialog-closed'])
def test_pending_example_cannot_overwrite_changed_or_canceled_input(studio,cancel):
    page,data,errors=image_page(studio)
    old=original_image_input(page);pending=[]
    def hold(route):
        if route.request.resource_type=='fetch':pending.append(route)
        else:route.continue_()
    page.route('**/workflow-guide-assets/example-city.webp',hold)
    dialog=open_example(page,'图片','qwen-default');dialog.get_by_role('button',name='使用示例素材',exact=True).click()
    expect(dialog.locator('.workflow-example-use-status')).to_contain_text('正在读取')
    page.wait_for_function('true')
    if cancel:
        dialog.get_by_role('button',name='关闭使用教程',exact=True).click()
        expect(dialog).to_have_count(0)
        for route in pending:route.abort()
        expect(page.locator('#prompt')).to_have_value(old)
    else:
        page.evaluate("const el=document.querySelector('#prompt');el.value='载入期间的新输入';el.dispatchEvent(new Event('input',{bubbles:true}));")
        body=(ROOT/'web/workflow-guide-assets/example-city.webp').read_bytes()
        for route in pending:route.fulfill(body=body,content_type='image/webp')
        expect(dialog.locator('.workflow-example-use-status')).to_contain_text('输入已变化')
        expect(page.locator('#prompt')).to_have_value('载入期间的新输入')
    expect(page.locator('#referenceList .ref')).to_have_count(1)
    assert not data['submitted'] and not errors


@pytest.mark.parametrize('with_video',[False,True],ids=['images','source-video'])
def test_video_example_undo_restores_advanced_segments_and_asset_bindings(studio,with_video,tmp_path):
    page,_,data,errors,_=install(studio)
    page.route('**/api/workflows',lambda r:r.fulfill(json={'defaults':{'视频':''},'workflows':[{**row,'ready':True} for row in catalog('视频')]}))
    page.reload();page.locator('.video-workflow-select option[value="h3-ref-turbo4-flow"]').wait_for(state='attached')
    page.locator('.dock [data-target="workbench"]').click()
    raw=io.BytesIO();Image.new('RGB',(128,128),'green').save(raw,format='PNG')
    page.locator('.asset-file-input').set_input_files({'name':'原人物.png','mimeType':'image/png','buffer':raw.getvalue()})
    page.wait_for_function("document.querySelector('.asset-grid .reference-asset img')?.naturalWidth>0")
    if with_video:
        video=tmp_path/'original.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=c=green:s=128x96:r=24:d=20','-an','-c:v','libx264','-pix_fmt','yuv420p',str(video)],check=True,capture_output=True)
        page.locator('.asset-file-input').set_input_files(video)
        page.wait_for_function("document.querySelectorAll('.asset-grid .reference-asset img').length===2&&[...document.querySelectorAll('.asset-grid .reference-asset img')].every(img=>img.naturalWidth>0)")
    old_id=page.locator('.asset-grid .reference-asset').first.get_attribute('data-asset-id')
    page.locator('.editor-mode-slot [data-ie-mode="segments"]').click()
    editor=page.locator('.interval-editor').first
    expect(editor.locator('.ie-prompt-label .reference-editor')).to_be_visible()
    editor.locator('.ie-prompt-label .reference-editor').fill('保留图1人物，修改本段背景')
    old_instruction=editor.locator('[data-ie-instruction]').input_value()
    old_segments=editor.locator('.ie-list [data-ie-select]').count()
    old_end=editor.locator('[data-ie-end]').input_value()
    dialog=open_example(page,'视频','h3-ref-turbo4-flow')
    dialog.get_by_role('button',name='使用示例素材',exact=True).click();expect(dialog).to_have_count(0)
    expect(page.locator('.asset-grid .reference-asset')).to_have_count(2)
    page.get_by_role('button',name='撤销示例回填',exact=True).click()
    expect(editor.locator('.ie-prompt-label .reference-editor')).to_be_visible()
    expect(editor.locator('[data-ie-instruction]')).to_have_value(old_instruction)
    expect(editor.locator('.ie-list [data-ie-select]')).to_have_count(old_segments)
    expect(page.locator('.asset-grid .reference-asset')).to_have_count(2 if with_video else 1)
    expect(page.locator('.asset-grid .reference-asset').first).to_have_attribute('data-asset-id',old_id)
    expect(editor.locator('[data-ie-end]')).to_have_value(old_end)
    expect(editor.locator('.reference-token.is-missing')).to_have_count(0)
    assert not data['submitted'] and not errors,errors


@pytest.mark.parametrize(('model','references'),[('qwen-image-2.1',2),('minimax-image',2),('krea2',0),('zimage',0),('moss',0)])
def test_legacy_service_examples_keep_model_routes_in_single_selector(studio,model,references):
    page,base,data,errors=studio
    page.route('**/api/image-studio/workflows',lambda r:r.fulfill(json={'defaults':{'图片':''},'workflows':[]}))
    page.goto(base+'/image-studio/')
    value='__native__:'+model
    page.locator(f'#imageWorkflow option[value="{value}"]').wait_for(state='attached')
    dialog=open_example(page,'图片',value);dialog.get_by_role('button',name='使用示例素材',exact=True).click()
    expect(dialog).to_have_count(0)
    expect(page.locator('#imageModel')).to_have_value(model)
    expect(page.locator('#referenceList .ref')).to_have_count(references)
    assert not data['submitted']
    page.locator('#generate').click();expect(page.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][0]['workflow_id']=='__legacy__' and data['submitted'][0]['model']==model
    assert not errors,errors


def test_missing_model_can_load_example_inputs_without_starting_generation(studio):
    page,base,data,errors=studio
    rows=[{**row,'ready':False} if row['id']=='qwen-default' else row for row in catalog('图片')]
    page.route('**/api/image-studio/workflows',lambda r:r.fulfill(json={'defaults':{'图片':'qwen-default'},'workflows':rows}))
    page.goto(base+'/image-studio/');page.locator('#imageWorkflow option[value="qwen-default"]').wait_for(state='attached')
    dialog=open_example(page,'图片','qwen-default')
    expect(dialog.locator('.workflow-example-use-status')).to_contain_text('可先回填')
    dialog.get_by_role('button',name='使用示例素材',exact=True).click();expect(dialog).to_have_count(0)
    expect(page.locator('#referenceList .ref')).to_have_count(2)
    expect(page.locator('#imageWorkflow')).to_have_value('qwen-default')
    assert not data['submitted'] and not errors


def test_default_video_example_keeps_automatic_model_preparation_route(studio):
    page,_,data,errors,_=install(studio)
    policy={'automatic':True,'base_steps':12,'version':1,'effective_mode':'standard','reference_workflow':'h3-ref-turbo4-flow','vram_gb':8}
    rows=[{**row,'ready':False} if row['id']=='h3-ref-turbo4-flow' else row for row in catalog('视频')]
    page.route('**/api/workflows',lambda r:r.fulfill(json={'defaults':{'视频':''},'hardware_acceleration':policy,'workflows':rows}))
    page.reload();page.locator('.video-workflow-select option[value="h3-ref-turbo4-flow"]').wait_for(state='attached')
    page.locator('.dock [data-target="workbench"]').click()
    dialog=open_example(page,'视频','')
    dialog.get_by_role('button',name='使用示例素材',exact=True).click();expect(dialog).to_have_count(0)
    expect(page.locator('.video-workflow-select')).to_have_value('')
    expect(page.locator('.asset-grid .reference-asset')).to_have_count(2)
    expect(page.locator('.steps-input')).to_have_value('4')
    assert not data['submitted']
    with page.expect_response(lambda response:response.request.method=='POST' and response.url.endswith(('/api/generate','/api/generate-upload'))):
        page.locator('.generate').click()
    expect(page.locator('.task-card')).to_have_count(1)
    import re
    field=re.search(r'name="workflow_id"\r?\n\r?\n([^\r\n]*)',data['submitted'][-1])
    assert field is None or field.group(1)==''
    assert not errors,errors
