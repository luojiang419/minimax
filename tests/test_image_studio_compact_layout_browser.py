"""窄窗口必须约束面板内部内容，不能仅检查页面是否出现横向滚动。"""
import io
from pathlib import Path

import pytest
from PIL import Image

from tests.test_image_studio_viewer_browser import expect, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / '.tmp/image-compact-layout'


@pytest.mark.parametrize('embedded', [False, True], ids=['web', 'desktop'])
def test_narrow_panels_keep_text_and_controls_inside(studio, embedded):
    page, frame, _, errors = open_page(studio, embedded)
    image = io.BytesIO()
    Image.new('RGB', (120, 160), '#997654').save(image, format='PNG')
    frame.locator('#references').set_input_files([
        {'name':f'参考图{index}.png', 'mimeType':'image/png', 'buffer':image.getvalue()}
        for index in range(1, 4)
    ])
    expect(frame.locator('.ref')).to_have_count(3)
    frame.evaluate('''() => {
        let note=document.querySelector('#modelPreparation');
        if(!note){note=document.createElement('p');note.id='modelPreparation';document.querySelector('.composer-scroll').prepend(note);}
        note.hidden=false;note.textContent='MiniMax Image资源已就绪，生成时自动启用后端';
        document.querySelector('#sizeHint').textContent='MiniMax Image支持原生4K；低于4MP时在较大采样画布缩小导出';
    }''')
    frame.locator('#prompt-editor').fill('保留人物和背景，将参考图片中的服装更换为另一张参考图的款式。' * 6)
    for index in [0, 2, 1]:
        frame.locator('.ref-mention').nth(index).click()
    OUT.mkdir(parents=True, exist_ok=True)
    for width, height in [(349, 840), (320, 640), (560, 720), (681, 720), (720, 720), (874, 720), (1280, 720)]:
        page.set_viewport_size({'width':width, 'height':height})
        frame.locator('#prompt-editor').focus()
        # 页面外层可能裁掉溢出内容，所以分别检查表单、输入区和预览面板。
        problems=frame.evaluate('''() => {
            const problems=[];
            for(const selector of ['.composer-head','.composer-scroll','.composer-bottom','.field-grid','.transparent-setting','#prompt-editor','.panel-title','.preview-footer']){
                const el=document.querySelector(selector);
                if(el.scrollWidth>el.clientWidth+1)problems.push({selector,client:el.clientWidth,scroll:el.scrollWidth});
            }
            const panel=document.querySelector('#form').getBoundingClientRect();
            for(const selector of ['.composer-head h2','#clearInput','#aspectRatio','#resolution','#steps','#count','#seed','#generate']){
                const box=document.querySelector(selector).getBoundingClientRect();
                if(box.left<panel.left-1||box.right>panel.right+1)problems.push({selector,left:box.left,right:box.right,panel:panel.toJSON()});
            }
            for(const selector of ['#modelPreparation','#sizeHint','.transparent-setting span']){
                const el=document.querySelector(selector),range=document.createRange();range.selectNodeContents(el);
                const box=el.getBoundingClientRect();
                for(const line of range.getClientRects())if(line.left<panel.left-1||line.right>panel.right+1||line.top<box.top-1||line.bottom>box.bottom+1)problems.push({selector,text:line.toJSON(),element:box.toJSON()});
            }
            return problems;
        }''')
        page.screenshot(path=str(OUT/f'{"desktop" if embedded else "web"}-{width}x{height}.png'))
        assert not problems, (width,height,problems)
    assert not errors, errors
