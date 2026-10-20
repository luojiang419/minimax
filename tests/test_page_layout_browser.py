"""底部标签栏占位、六页边距和嵌入工作区的真实浏览器验收。"""
import json
from pathlib import Path

import pytest

from tests.test_image_studio_viewer_browser import expect
from tests.test_shared_browser_workbench import install

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/bottom-tabs-193'


@pytest.mark.parametrize('width,height', [(1280, 818), (1024, 600), (2160, 1200), (320, 568), (390, 844), (844, 390)])
def test_tabs_reserve_space_and_all_pages_share_insets(studio, width, height):
    page, _, _, errors, _ = install(studio)
    page.set_viewport_size({'width': width, 'height': height})
    OUT.mkdir(parents=True, exist_ok=True)
    report = []
    initial = None
    for name in ('overview', 'image', 'workbench', 'clone', 'works', 'settings'):
        page.locator(f'.dock [data-target="{name}"]').click()
        section = page.locator(f'.page[data-page="{name}"]')
        expect(section).to_be_visible()
        box = section.bounding_box()
        dock = page.locator('.app > .dock').bounding_box()
        assert abs(box['y'] + box['height'] - dock['y']) <= 1, (name, box, dock)
        assert abs(dock['x'] - box['x']) <= 1 and abs(dock['width'] - box['width']) <= 1
        assert abs(dock['y'] + dock['height'] - height) <= 1
        padding = section.evaluate('el => { const s = getComputedStyle(el); return [s.paddingTop,s.paddingRight,s.paddingBottom,s.paddingLeft]; }')
        initial = initial or padding
        assert padding == initial, (name, padding, initial)
        assert padding[0] == padding[2]
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        if name in ('image', 'clone'):
            frame = page.frame_locator('.image-studio-frame' if name == 'image' else '.clone-center-frame')
            root = frame.locator('.studio' if name == 'image' else 'main')
            expect(root).to_be_visible()
            assert root.evaluate('el => getComputedStyle(el).padding') == '0px'
            assert frame.locator('body').evaluate('() => document.documentElement.scrollWidth <= innerWidth')
            if name == 'image' and width > 1000:
                workspace = frame.locator('.workspace').bounding_box()
                assert abs(dock['y'] - workspace['y'] - workspace['height'] - float(padding[2][:-2])) <= 1
            if name == 'clone':
                layout = frame.locator('.layout').bounding_box()
                assert abs(dock['y'] - layout['y'] - layout['height'] - float(padding[2][:-2])) <= 1
        if name == 'workbench' and width > 1000:
            work = page.locator('.workbench').bounding_box()
            assert abs(dock['y'] - work['y'] - work['height'] - float(padding[2][:-2])) <= 1
        report.append({'page': name, 'box': box, 'tabs': dock, 'padding': padding})
        page.screenshot(path=str(OUT / f'{width}-{height}-{name}.png'))
    (OUT / f'{width}-{height}.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    assert not errors, errors
