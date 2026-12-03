from pathlib import Path

from tests.test_image_studio_viewer_browser import expect
from tests.test_works_media_browser import install

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/works-inspector251'


def test_inspector_empty_image_and_normalized_metadata(studio):
    page,_,works,_,errors = install(studio)
    panel = page.locator('.works-inspector')
    expect(panel.locator('[data-inspector-action="download"]')).to_be_disabled()
    expect(panel.locator('.inspector-kind')).to_be_hidden()
    page.get_by_role("combobox", name="作品类型筛选").select_option("image")
    expect(page.locator('.work-card').first.locator('.work-card-heading span')).to_contain_text('图片')
    page.locator('.work-card').first.click()
    expect(panel.locator('.inspector-kind')).to_have_text('图片')
    expect(panel.locator('[data-work-detail="mode"]')).to_have_text('图片创作')
    expect(panel.locator('[data-work-detail="spec"]')).to_have_text('512 × 768')
    assert panel.locator('.inspector-title').bounding_box()['height'] <= 20
    expect(panel.locator('[data-inspector-action="download"]')).to_be_enabled()
    assert panel.locator('.inspector-actions > button').count() == 3
    assert panel.locator('.inspector-danger > [data-inspector-action="delete"]').count() == 1
    OUT.mkdir(parents=True,exist_ok=True)
    panel.screenshot(path=str(OUT/'image-details-dark.png'))
    page.evaluate('document.querySelector("#minimax-plan").classList.add("theme-ivory")')
    panel.screenshot(path=str(OUT/'image-details-ivory.png'))
    assert not errors,errors


def test_long_filename_id_copy_and_existing_preview_actions(studio):
    page,_,works,_,errors = install(studio)
    name = '本地H3-' + '长文件名测试-' * 8 + '20261029-093610.mp4'
    work = next(item for item in reversed(works) if item['media_type'] == 'video')
    work.update(filename=name,id='file:'+name,output='/outputs/'+name,mode='keyframes',resolution='',duration=0,width=0,height=0)
    page.locator('.refresh-works').click()
    expect(page.locator('.work-card').first.locator('.work-info strong')).to_have_text(name)
    page.locator('.work-card').first.click()
    panel = page.locator('.works-inspector')
    expect(panel.locator('[data-work-detail="mode"]')).to_have_text('首尾帧')
    expect(panel.locator('[data-work-detail="spec"]')).to_have_text('暂无信息')
    expect(panel.locator('[data-work-detail="elapsed"]')).to_have_text('未记录')
    expect(panel.locator('.inspector-id-row > span')).to_have_text('文件标识')
    expect(panel.locator('.inspector-title')).to_have_attribute('title',name)
    expect(panel.locator('[data-work-detail="id"]')).to_have_attribute('title','file:'+name)
    assert panel.locator('.inspector-title').bounding_box()['height'] <= 43
    assert panel.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
    page.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async value=>{window.__copiedInspectorId=value}}})")
    panel.locator('.inspector-copy-id').click()
    page.wait_for_function('value=>window.__copiedInspectorId===value',arg='file:'+name)
    page.locator('.work-card').nth(1).click()
    expect(panel.locator('.inspector-copy-id')).to_have_attribute('title','复制完整标识')
    page.locator('.work-card').first.click()
    panel.locator('.large-preview').focus()
    page.keyboard.press('Enter')
    expect(page.locator('.player-modal')).to_have_class('modal-layer player-modal open')
    page.locator('[aria-label="关闭播放器"]').click()
    panel.locator('[data-inspector-action="download"]').click()
    page.wait_for_function("name=>window.__mediaCommands.some(item=>item.command==='download_work'&&item.args.sourceFilename===name)",arg=name)
    panel.locator('[data-inspector-action="prompt"]').click()
    expect(page.locator('.prompt-modal')).to_have_class('modal-layer prompt-modal open')
    page.locator('[aria-label="关闭提示词"]').click()
    page.once('dialog',lambda dialog:dialog.dismiss())
    panel.locator('[data-inspector-action="delete"]').click()
    expect(page.locator('.work-card')).to_have_count(24)
    OUT.mkdir(parents=True,exist_ok=True)
    panel.screenshot(path=str(OUT/'long-video-details.png'))
    assert not errors,errors


def test_prompt_copy_preserves_full_text_stays_visible_and_reports_failures(studio):
    page,_,works,_,errors = install(studio)
    value = '\n中文提示词 <Subject 1> & "细节"\n' + ('完整内容与换行。\n' * 100) + '末尾内容\n'
    works[-1]['prompt'] = value
    page.locator('.refresh-works').click()
    page.wait_for_function('!document.querySelector(".works-grid").getAttribute("aria-busy").includes("true")')
    page.locator('.work-card').first.click()
    page.locator('[data-inspector-action="prompt"]').click()
    button = page.locator('.prompt-copy-button')
    expect(button).to_have_text('复制提示词')
    expect(button).to_be_enabled()
    page.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async value=>{window.__copiedPrompt=value}}})")
    before = button.bounding_box()
    assert page.locator('.prompt-dialog > p').evaluate('(e)=>e.scrollHeight>e.clientHeight')
    page.locator('.prompt-dialog > p').evaluate('(e)=>e.scrollTop=e.scrollHeight')
    assert abs(button.bounding_box()['y'] - before['y']) < 1
    button.click()
    expect(button).to_have_text('已复制')
    assert page.evaluate('window.__copiedPrompt') == value
    expect(page.locator('.prompt-modal')).to_have_class('modal-layer prompt-modal open')
    page.locator('[aria-label="关闭提示词"]').click()
    page.locator('[data-inspector-action="prompt"]').click()
    expect(button).to_have_text('复制提示词')
    page.evaluate("()=>{navigator.clipboard.writeText=async()=>{throw new Error('fixture permission denied')}}")
    button.click()
    expect(button).to_have_text('复制失败')
    expect(button).to_be_enabled()
    page.locator('[aria-label="关闭提示词"]').click()
    page.locator('[data-inspector-action="prompt"]').click()
    page.evaluate("()=>{Object.defineProperty(navigator,'clipboard',{configurable:true,value:undefined});document.execCommand=command=>{window.__fallbackPrompt=document.body.lastElementChild.value;return command==='copy'}}")
    button.click()
    expect(button).to_have_text('已复制')
    assert page.evaluate('window.__fallbackPrompt') == value
    assert page.locator('body > textarea').count() == 0
    page.locator('[aria-label="关闭提示词"]').click()
    works[-1]['prompt'] = ''
    page.locator('.refresh-works').click()
    page.wait_for_function('!document.querySelector(".works-grid").getAttribute("aria-busy").includes("true")')
    page.locator('[data-inspector-action="prompt"]').click()
    expect(button).to_be_disabled()
    assert not errors,errors
