"""图片页优化快照、阶段、提示词审阅与原文回填，不调用GPU。"""
import time
import pytest

from tests.test_image_studio_viewer_browser import expect, open_page

pytest_plugins=('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('embedded',[False,True])
@pytest.mark.parametrize('status',['not_configured','disabled'])
def test_skipped_optimization_displays_original_prompt(studio,embedded,status):
    _page,_base,data,errors=studio
    original='红色杯子，保持文字。'
    data['images'][0].update(raw_prompt=original,generation_prompt=original,optimize_prompt=True,
        optimized_prompt=None,prompt_optimizer={'source':'original','status':status})
    _page,frame,_,_=open_page(studio,embedded=embedded)
    frame.locator('#viewPrompt').click()
    expect(frame.locator('#optimizerInfo')).to_contain_text('使用原始提示词生成')
    expect(frame.locator('#rawPromptView')).to_have_value(original)
    expect(frame.locator('#generationPromptView')).to_have_value(original)
    expect(frame.locator('[data-copy-prompt="optimizedPromptView"]')).to_be_disabled()
    assert not errors,errors


def test_official_prompt_details_and_raw_request_restoration(studio):
    page,_base,data,errors=studio
    original='茶壶换成红色，其他保持不变。'
    optimized='将图像中的茶壶改成红色，保持造型、位置、光线及其余内容不变。'
    data['images'][0].update(raw_prompt=original,optimized_prompt=optimized,generation_prompt=optimized+'\n对齐完整画布。',job_id='original-job',
        prompt_optimizer={'status':'completed','source':'assistant','name':'Flash助手','model':'test-flash','task':'edit','vision':False,'elapsed_seconds':1.2})
    page.route('**/api/image-studio/jobs/original-job',lambda route:route.fulfill(json={
        'id':'original-job','prompt':'legacy expanded prompt','raw_prompt':original,'optimized_prompt':optimized,
        'size':'512x512','steps':4,'total':1,'references':[]}))
    page,frame,_,_=open_page(studio)
    frame.locator('#viewPrompt').click()
    expect(frame.locator('#promptDialog')).to_be_visible()
    expect(frame.locator('#rawPromptView')).to_have_value(original)
    expect(frame.locator('#optimizedPromptView')).to_have_value(optimized)
    expect(frame.locator('#optimizerInfo')).to_contain_text('Qwen2.1 官方编辑规范')
    assert frame.locator('#generationPromptView').input_value().endswith('对齐完整画布。')
    frame.locator('#closePromptDialog').click();frame.locator('#useReference').click()
    expect(frame.locator('#prompt')).to_have_value(original)
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][0]['prompt']==original and data['submitted'][0]['optimize_prompt'] is True
    assert not errors,errors


def test_optimization_stage_is_explicit_and_does_not_lock_new_input(studio):
    _page,frame,data,errors=open_page(studio)
    frame.locator('#prompt-editor').fill('第一条原始需求');frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    first=data['jobs'][0];first.update(phase='prompt',optimize_prompt=True,message='AI助手正在按Qwen2.1官方规范优化需求')
    frame.locator('#refresh').click()
    expect(frame.locator('#progressTitle')).to_have_text('AI 正在优化图片提示词')
    expect(frame.locator('[data-image-step="0"]')).to_have_class('is-active')
    frame.locator('#prompt-editor').fill('第二条新的需求');frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(2)
    assert [item['prompt'] for item in data['submitted']]==['第一条原始需求','第二条新的需求']
    assert all(item['optimize_prompt'] for item in data['submitted'])
    first.update(status='failed',phase='prompt_failed',error='AI优化失败，未开始生成',finished_at=time.time())
    frame.locator('#gallery [data-job-id="job-1"]').click();frame.locator('#refresh').click()
    expect(frame.locator('#progressTitle')).to_have_text('提示词优化失败')
    expect(frame.locator('#generate')).to_be_enabled()
    assert not errors,errors
