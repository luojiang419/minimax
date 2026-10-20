"""正式共享引用编辑器与克隆页面的浏览器回归，隔离生成服务。"""
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect, open_page

pytest_plugins=('tests.test_browser_material_queue','tests.test_image_studio_viewer_browser')

OUT = Path(__file__).resolve().parents[1] / 'outputs/material-mentions-192'


def open_editor(page, base, server):
    page.route('**/reference-editor-fixture', lambda route: route.fulfill(
        content_type='text/html', body='<html><head><meta charset="utf-8"></head><body></body></html>'))
    page.goto(base + '/reference-editor-fixture')
    page.evaluate("""async () => {
      const {ReferenceMenu, referenceEntries} = await import('/assets/studio/references.js');
      document.body.innerHTML = '<link rel="stylesheet" href="/assets/studio/references.css"><main style="width:300px;margin:280px 16px 0"><textarea class="work-prompt" id="fixture" maxlength="7000" aria-label="测试需求"></textarea><div class="mention-menu" role="listbox"></div></main>';
      window.assets = [
        {id:'v',video:true,file:{name:'动作视频.mp4'}},
        {id:'a',file:{name:'目标人物.png'},url:'/reference-fixture.png'},
        {id:'b',file:{name:'目标人物.png'},url:'/reference-fixture.png'},
        {id:'s',audio:true,file:{name:'环境声音.wav'}}
      ];
      window.refs = new ReferenceMenu(document.querySelector('main'), () => referenceEntries(window.assets));
    }""")
    page.route('**/reference-fixture.png', lambda route: route.fulfill(body=server.picture, content_type='image/png'))
    return page.locator('.reference-editor'), page.locator('#fixture')


def test_picker_chinese_search_keyboard_caret_and_preview(material_server):
    page, base, server, errors = material_server
    editor, protocol = open_editor(page, base, server)
    editor.fill('将@视频')
    expect(page.locator('.mention-menu [role=option]')).to_have_count(1)
    editor.press('Enter')
    expect(protocol).to_have_value('将<Video 1> ')
    editor.press('End')
    page.keyboard.insert_text('的人物换成@目标')
    expect(page.locator('.mention-menu [role=option]')).to_have_count(2)
    editor.press('ArrowDown')
    editor.press('Enter')
    expect(protocol).to_have_value('将<Video 1> 的人物换成<Picture 2> ')
    expect(editor.locator('.reference-token')).to_have_count(2)
    assert '<Picture' not in editor.inner_text() and '<Video' not in editor.inner_text()
    expect(editor).to_contain_text('视频1 · 动作视频.mp4')
    expect(editor).to_contain_text('图片2 · 目标人物.png')
    editor.locator('.reference-token').last.click()
    expect(page.locator('.reference-preview')).to_be_visible()
    expect(page.locator('.reference-preview img')).to_have_attribute('src', '/reference-fixture.png')
    page.locator('.reference-preview button').click()
    expect(page.locator('.reference-preview')).to_be_hidden()
    editor.fill('开头结尾')
    editor.press('Home')
    editor.press('ArrowRight')
    editor.press('ArrowRight')
    page.keyboard.insert_text('@音频')
    editor.press('Enter')
    expect(protocol).to_have_value('开头<Audio 1> 结尾')
    editor.fill('@不存在')
    expect(page.locator('.mention-menu')).to_contain_text('没有匹配素材')
    editor.press('Escape')
    expect(editor).to_have_attribute('aria-expanded', 'false')
    assert not errors, errors


def test_history_reorder_remove_undo_paste_multiline_and_limit(material_server):
    page, base, server, errors = material_server
    editor, protocol = open_editor(page, base, server)
    page.evaluate("document.querySelector('#fixture').value='将<Video 1>的人物换成<Picture 1>\\n第二行：<Picture 2>'")
    expect(editor.locator('.reference-token')).to_have_count(3)
    editor.click()
    editor.press('Control+End')
    page.keyboard.insert_text('文字')
    editor.press('Enter')
    page.keyboard.insert_text('第三行')
    assert '\n第二行：' in protocol.input_value() and '\n第三行' in protocol.input_value()
    page.evaluate("""async () => {
      const {referenceEntries,remapReferences}=await import('/assets/studio/references.js');
      const input=document.querySelector('#fixture'), before=referenceEntries(assets);
      [assets[1],assets[2]]=[assets[2],assets[1]];
      input.value=remapReferences(input.value,before,referenceEntries(assets)); refs.refresh();
    }""")
    assert '<Picture 2>\n第二行：<Picture 1>' in protocol.input_value()
    assert editor.locator('.reference-token').nth(1).get_attribute('data-asset-id') == 'a'
    page.evaluate("document.querySelector('#fixture').value=''")
    editor.fill('前文')
    editor.press('Control+End')
    page.keyboard.insert_text('@图片1')
    editor.press('Enter')
    expect(protocol).to_have_value('前文<Picture 1> ')
    editor.press('Control+z')
    assert '<Picture 1>' not in protocol.input_value()
    editor.press('Control+y')
    expect(editor.locator('.reference-token')).to_have_count(1)
    # 被移除素材即使从浏览器撤销栈恢复，也必须保持失效，不能串到其他同名素材。
    page.evaluate("assets=assets.filter(item=>item.id!=='b')")
    page.keyboard.insert_text('后文')
    assert '[已移除素材：目标人物.png]' in protocol.input_value()
    page.evaluate("document.querySelector('#fixture').value='已有草稿'")
    editor.click()
    editor.press('Control+End')
    editor.evaluate(r"""el => {
      const data=new DataTransfer(); data.setData('text/html','<img src=x onerror=alert(1)>');
      data.setData('text/plain','\n<Picture 1>\n末尾');
      el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
    }""")
    expect(protocol).to_have_value('已有草稿\n<Picture 1>\n末尾')
    expect(editor.locator('.reference-token')).to_have_count(1)
    assert editor.locator('[onerror]').count() == 0
    editor.press('Control+a')
    editor.press('Backspace')
    expect(protocol).to_have_value('')
    page.keyboard.insert_text('第一行')
    editor.press('Enter')
    editor.press('Enter')
    page.keyboard.insert_text('第三行@图片')
    editor.press('Enter')
    expect(protocol).to_have_value('第一行\n\n第三行<Picture 1> ')
    editor.press('Control+a')
    copied = editor.evaluate("""el => {
      const data=new DataTransfer(); el.dispatchEvent(new ClipboardEvent('copy',{clipboardData:data,bubbles:true,cancelable:true}));
      return data.getData('text/plain');
    }""")
    assert copied == protocol.input_value()
    editor.evaluate("""el => {
      el.dispatchEvent(new ClipboardEvent('cut',{clipboardData:new DataTransfer(),bubbles:true,cancelable:true}));
    }""")
    expect(protocol).to_have_value('')
    # 使用实际浏览器输入验证 7000 字协议上限，长粘贴不能覆盖草稿。
    editor.fill('a' * 6999)
    editor.press('End')
    page.keyboard.insert_text('b')
    assert len(protocol.input_value()) == 7000
    page.keyboard.insert_text('c')
    assert len(protocol.input_value()) == 7000
    assert not errors, errors


def test_composition_atomic_delete_and_selection_replace(material_server):
    page, base, server, errors = material_server
    editor, protocol = open_editor(page, base, server)
    editor.focus()
    editor.dispatch_event('compositionstart')
    page.keyboard.insert_text('@图片')
    assert 'open' not in page.locator('.mention-menu').get_attribute('class')
    editor.dispatch_event('compositionend')
    expect(page.locator('.mention-menu [role=option]')).to_have_count(2)
    editor.press('Enter')
    expect(protocol).to_have_value('<Picture 1> ')
    editor.press('Backspace')
    editor.press('Backspace')
    expect(protocol).to_have_value('')
    expect(editor.locator('.reference-token')).to_have_count(0)
    editor.press('Control+z')
    expect(editor.locator('.reference-token')).to_have_count(1)
    page.evaluate("""() => {
      const input=document.querySelector('#fixture'); input.value='前文占位后文';
      input.focus(); input.setSelectionRange(2,4); refs.use(refs.entries()[1],true);
    }""")
    expect(protocol).to_have_value('前文<Picture 1> 后文')
    assert not errors, errors


@pytest.mark.parametrize('surface', ['desktop', 'web', 'mobile'])
def test_real_clone_material_chips_compile_and_delete(material_server, source_video, surface):
    page, base, server, errors = material_server
    server.gate.set()
    if surface == 'mobile':
        page.set_viewport_size({'width':390, 'height':844})
    page.goto(base + ('/assets/clone-center/index.html' if surface == 'web' else '/clone-center/index.html'))
    if surface == 'mobile':
        page.locator('[data-clone-mobile-target=workspace]').click()
        page.locator('#assetsToggle').click()
    page.locator('#videoFile').set_input_files(str(source_video))
    expect(page.locator('#sourceMeta')).to_contain_text('12.0 s')
    page.locator('#outTime').fill('2')
    page.locator('#materialFiles').set_input_files({'name':'目标人物.png','mimeType':'image/png','buffer':server.picture})
    if surface == 'mobile':
        page.locator('#assetsToggle').click()
    editor = page.locator('#supplement-editor')
    editor.fill('将')
    page.locator('#sourceReference button').click()
    page.keyboard.insert_text('的人物换成')
    page.locator('#materialSlots .material-reference').click()
    page.keyboard.insert_text('中的人物，保持原片动作和镜头。')
    expect(editor.locator('.reference-token')).to_have_count(2)
    original = page.locator('#supplement').input_value()
    assert original == '将<Video 1> 的人物换成<Picture 1> 中的人物，保持原片动作和镜头。'
    expect(page.locator('#generate')).to_be_enabled()
    assert '<Video 1>' not in editor.inner_text()
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'clone-{surface}.png'))
    page.locator('#lightweightPromptOpen').click()
    expect(page.locator('#lightweightPromptText')).to_have_value('preserve <Video 1>', timeout=25000)
    assert server.clones == []
    page.locator('#lightweightPromptClose').click()
    page.locator('[data-material-remove]').click()
    expect(editor.locator('.is-missing')).to_have_count(1)
    expect(page.locator('#generate')).to_be_disabled()
    assert '已移除素材' in page.locator('#generateHint').inner_text()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert not errors, errors


@pytest.mark.parametrize('surface', ['desktop', 'web', 'mobile'])
def test_video_creation_chips_and_keyframes(material_server, surface):
    page, base, server, errors = material_server
    if surface == 'mobile':
        page.set_viewport_size({'width':390, 'height':844})
    page.goto(base + ('/desktop/index.html' if surface == 'desktop' else '/'))
    page.locator('.dock [data-target=workbench]').click()
    with page.expect_file_chooser() as chooser:
        page.locator('.add-asset').click()
    chooser.value.set_files([
        {'name':'人物.png','mimeType':'image/png','buffer':server.picture},
        {'name':'衣服.png','mimeType':'image/png','buffer':server.picture},
    ])
    expect(page.locator('.asset-caption')).to_have_count(2)
    expect(page.locator('.asset-preview img')).to_have_count(2)
    editor, protocol = page.locator('.reference-editor'), page.locator('.work-prompt')
    editor.fill('让')
    page.locator('.asset-caption').first.click()
    page.keyboard.insert_text('的人物穿上')
    page.locator('.asset-caption').last.click()
    page.keyboard.insert_text('中的衣服。')
    expect(protocol).to_have_value('让<Picture 1> 的人物穿上<Picture 2> 中的衣服。')
    expect(editor.locator('.reference-token')).to_have_count(2)
    assert '<Picture' not in editor.inner_text()
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'video-{surface}.png'))
    # 模式切换时原标签按实际首尾帧显示，并保留图片缩略图。
    page.locator('[data-work-mode=keyframes]').click()
    with page.expect_file_chooser() as chooser:
        page.locator('.add-asset').first.click()
    chooser.value.set_files({'name':'首帧.png','mimeType':'image/png','buffer':server.picture})
    expect(page.locator('.asset-preview img')).to_have_count(1)
    editor.fill('从@首帧')
    expect(page.locator('.mention-menu [role=option]')).to_have_count(1)
    editor.press('Enter')
    expect(editor.locator('.reference-token')).to_contain_text('首帧 · 首帧.png')
    expect(protocol).to_have_value('从<Picture 1> ')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert not errors, errors


@pytest.mark.parametrize('surface', ['desktop', 'web', 'mobile'])
def test_image_creation_reference_request_and_invalid_removal(material_server, surface):
    page, base, server, errors = material_server
    server.gate.set()
    if surface == 'mobile': page.set_viewport_size({'width':390,'height':844})
    page.goto(base + ('/desktop/image-studio/index.html' if surface=='desktop' else '/image-studio/'))
    page.locator('#references').set_input_files([
        {'name':'人物.png','mimeType':'image/png','buffer':server.picture},
        {'name':'衣服.png','mimeType':'image/png','buffer':server.picture},
    ])
    expect(page.locator('.ref-mention')).to_have_count(2)
    editor=page.locator('#prompt-editor')
    editor.fill('让')
    page.locator('.ref-mention').first.click()
    page.keyboard.insert_text('的人物穿上@衣服')
    expect(page.locator('.mention-menu.open [role=option]')).to_have_count(1)
    editor.press('Enter')
    page.keyboard.insert_text('中的衣服。')
    expect(page.locator('#prompt')).to_have_value('让<Picture 1> 的人物穿上<Picture 2> 中的衣服。')
    expect(editor.locator('.reference-token')).to_have_count(2)
    page.screenshot(path=str(OUT / f'image-{surface}.png'))
    page.locator('#generate').click()
    page.wait_for_function("document.querySelector('#gallery [data-job-id=\"image-1\"]')!==null")
    assert server.image_inputs[0]['prompt']=='让参考图1 的人物穿上参考图2 中的衣服。'
    assert len(server.image_inputs[0]['image'])==2
    page.locator('.ref > button:not(.ref-mention)').first.click()
    expect(editor.locator('.is-missing')).to_have_count(1)
    expect(page.locator('#generate')).to_be_disabled()
    page.locator('#clearInput').click()
    expect(page.locator('#prompt')).to_have_value('')
    expect(page.locator('#generate')).to_be_enabled()
    editor.fill('保留当前参考图的颜色')
    expect(page.locator('#generate')).to_be_enabled()
    assert not errors, errors


def test_readonly_prompt_views_use_job_references_and_model_mapping(studio):
    _, _, data, errors=studio
    data['images'][0].update(raw_prompt='把参考图1中的人换成参考图2的衣服',
        optimized_prompt='将<image1>人物换成<image2>的衣服',generation_prompt='保持<image2>衣服的细节',
        references=[{'name':'历史人物.png','url':'/test-image/b.png'}, {'name':'历史衣服.png','url':'/test-image/c.png'}],
        prompt_reference_map=[{'original':1,'image':'<image1>'},{'original':2,'image':'<image2>'}])
    _, frame, _, _=open_page(studio)
    frame.locator('#viewPrompt').click()
    expect(frame.locator('#rawPromptView-editor .reference-token')).to_have_count(2)
    expect(frame.locator('#optimizedPromptView-editor .reference-token')).to_have_count(2)
    assert '<image' not in frame.locator('#optimizedPromptView-editor').inner_text()
    assert frame.locator('#optimizedPromptView-editor').get_attribute('contenteditable')=='false'
    frame.locator('#rawPromptView-editor .reference-token').first.click()
    expect(frame.locator('.reference-preview:not([hidden]) img')).to_have_attribute('src',studio[1]+'/test-image/b.png')
    assert not errors, errors
