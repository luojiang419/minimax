"""参考图完整换行、自适应与预览退场的浏览器验收，隔离生成服务。"""
import json
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect, open_page
from tests.test_shared_browser_workbench import install

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/image-reference-layout-195'


def add_pictures(studio, frame, count):
    picture = studio[0].request.get(studio[1] + '/test-image/a.png').body()
    frame.locator('#references').set_input_files([
        {'name': f'很长的原始文件名-参考素材-{index}.png', 'mimeType': 'image/png', 'buffer': picture}
        for index in range(count)
    ])
    expect(frame.locator('#referenceCount')).to_have_text(f'{count} / 20')
    expect(frame.locator('#generate')).to_be_enabled()


@pytest.mark.parametrize('surface', ['standalone', 'embedded', 'workbench'])
def test_grid_fits_after_upload_resize_and_remove(studio, surface):
    page = studio[0]
    if surface == 'workbench':
        install(studio)
        page.locator('.dock [data-target=image]').click()
        frame = page.frame_locator('.image-studio-frame')
    else:
        _, frame, _, _ = open_page(studio, surface == 'embedded')
    OUT.mkdir(parents=True, exist_ok=True)
    report = []
    for count in [1, 4, 9, 19, 20]:
        if count != 1:
            frame.locator('#clearRefs').click()
        add_pictures(studio, frame, count)
        sizes = []
        for width, height in [(1280, 820), (1280, 720), (1024, 600), (1920, 1080), (390, 844), (844, 390)]:
            page.set_viewport_size({'width': width, 'height': height})
            # 等待 ResizeObserver 完成新布局，再检查每一张卡片及其操作入口。
            page.wait_for_timeout(80)
            geometry = frame.locator('#referenceList').evaluate('''list => {
              const box = el => {const r=el.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom};};
              return {list:box(list), cards:[...list.children].map(box),
                labels:[...list.querySelectorAll('.ref-mention')].map(el=>({text:el.textContent,...box(el)})),
                settings:box(document.querySelector('.size-settings')),
                clientWidth:list.clientWidth,scrollWidth:list.scrollWidth,
                clientHeight:list.clientHeight,scrollHeight:list.scrollHeight};
            }''')
            assert geometry['scrollWidth'] <= geometry['clientWidth'] + 1, geometry
            assert geometry['scrollHeight'] <= geometry['clientHeight'] + 1, geometry
            grid = geometry['list']
            sizes.append(geometry['cards'][0]['h'])
            for card in geometry['cards']:
                assert card['h'] >= 30, (surface, count, width, height, geometry)
                assert card['x'] >= grid['x'] - 1 and card['right'] <= grid['right'] + 1
                assert card['y'] >= grid['y'] - 1 and card['bottom'] <= grid['bottom'] + 1
                assert card['bottom'] <= geometry['settings']['y'], geometry
            assert [label['text'] for label in geometry['labels']] == [f'图片{i+1}' for i in range(count)]
            assert frame.locator('.composer-bottom p').count() == 0
            assert frame.locator('body').evaluate('() => document.documentElement.scrollWidth <= innerWidth')
            if surface == 'workbench' and count == 20:
                page.screenshot(path=str(OUT / f'workbench-20-{width}x{height}.png'))
            if width == 1280 and height == 820:
                if surface == 'workbench':
                    assert frame.locator('.composer-scroll').evaluate('el=>el.scrollHeight<=el.clientHeight+1')
                page.screenshot(path=str(OUT / f'{surface}-{count}-default.png'))
            report.append({'count':count, 'width':width, 'height':height, **geometry})
        if count == 1:
            few_sizes = sizes
        if count == 20:
            assert all(many < few for many, few in zip(sizes, few_sizes)), (surface, sizes, few_sizes)
    # 删除图片后放大并重新排布，引用协议仍按稳定 ID 更新。
    frame.locator('.ref-mention').last.click()
    expect(frame.locator('#prompt-editor .reference-token > span')).to_have_text('图片20')
    frame.locator('.ref > button:not(.ref-mention)').first.click()
    expect(frame.locator('#prompt-editor .reference-token > span')).to_have_text('图片19')
    (OUT / f'{surface}.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    assert not studio[3], studio[3]


@pytest.mark.parametrize('embedded', [False, True])
def test_small_hover_preview_fades_and_can_be_reentered(studio, embedded):
    page, frame, _, errors = open_page(studio, embedded)
    add_pictures(studio, frame, 2)
    frame.locator('.ref-mention').first.click()
    token = frame.locator('#prompt-editor .reference-token')
    expect(token.locator('span')).to_have_text('图片1')
    token.hover()
    preview = frame.locator('.composer-bottom .reference-preview')
    expect(preview).to_be_visible()
    assert preview.bounding_box()['width'] <= 200
    assert preview.locator('img').bounding_box()['height'] <= 160
    page.screenshot(path=str(OUT / f'preview-{embedded}.png'))
    preview.hover()
    page.wait_for_timeout(400)
    expect(preview).to_be_visible()
    frame.locator('.composer-head').hover()
    expect(preview).to_have_class('reference-preview is-closing')
    opacity = preview.evaluate('el=>Number(getComputedStyle(el).opacity)')
    assert 0 <= opacity <= 1
    # 渐隐过程中重新移入引用，取消隐藏计时。
    token.hover()
    page.wait_for_timeout(220)
    expect(preview).to_be_visible()
    frame.locator('.composer-head').hover()
    expect(preview).to_be_hidden()
    token.click()
    expect(preview).to_be_visible()
    token.press('Escape')
    expect(preview).to_be_hidden()
    page.emulate_media(reduced_motion='reduce')
    token.click()
    frame.locator('.composer-head').hover()
    expect(preview).to_be_hidden()
    assert not errors, errors
