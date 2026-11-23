"""图片画幅/分辨率联动、Qwen 尺寸边界和旧草稿兼容的浏览器验收。"""
import json
from pathlib import Path

import pytest

from app.qwen_workflow import generation_size, parse_size
from tests.test_image_studio_viewer_browser import expect, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / '.tmp/image-size-selectors'


@pytest.mark.parametrize('embedded', [False, True])
def test_all_presets_are_valid_and_keep_resolution_when_changing_aspect(studio, embedded):
    page, frame, data, errors = open_page(studio, embedded)
    aspects = frame.locator('#aspectRatio option').evaluate_all('els=>els.map(el=>el.value).filter(v=>v!=="custom")')
    assert {'1:1', '16:9', '9:16', '4:3', '3:4', '3:2', '2:3', '4:1', '1:4', '21:9'} <= set(aspects)
    for aspect in aspects:
        frame.locator('#aspectRatio').select_option(aspect)
        for tier in ['512', '1024', '2048', '4096']:
            frame.locator('#resolution').select_option(tier)
            width, height = parse_size(frame.locator('#size').input_value())
            x, y = map(int, aspect.split(':'))
            assert width * y == height * x
            sample = generation_size(width, height)
            assert sample[0] * sample[1] <= 2048 ** 2
    frame.locator('#aspectRatio').select_option('4:1')
    frame.locator('#resolution').select_option('4096')
    page.reload()
    frame = page.frames[1] if embedded else page.main_frame
    expect(frame.locator('#resolution')).to_have_value('4096')
    frame.locator('#aspectRatio').select_option('1:1')
    expect(frame.locator('#resolution')).to_have_value('4096')
    expect(frame.locator('#size')).to_have_value('4096x4096')
    frame.locator('#aspectRatio').select_option('9:16')
    frame.locator('#resolution').select_option('2048')
    size = frame.locator('#size').input_value()
    frame.locator('#prompt-editor').fill('验证竖幅 2K 参数')
    frame.locator('#generate').click()
    # 本地排队卡片会先出现；等待服务端 job-1 返回后再核对实际请求。
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_have_count(1)
    assert data['submitted'][0]['size'] == size
    assert not errors, errors


@pytest.mark.parametrize('size', ['768x1344', '1216x832', '2752x1536', '777x555', '64x64', '4096x4096'])
def test_legacy_draft_keeps_exact_dimensions_after_reload_and_submission(studio, size):
    page = studio[0]
    draft = json.dumps({'prompt': '保留历史精确尺寸', 'size': size, 'steps': '12', 'seed': '0'})
    page.add_init_script(f"localStorage.setItem('minimax-image-studio-draft-v1', {json.dumps(draft)})")
    _, frame, data, errors = open_page(studio)
    expect(frame.locator('#size')).to_have_value(size)
    page.reload()
    expect(frame.locator('#size')).to_have_value(size)
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(1)
    assert data['submitted'][0]['size'] == size
    assert data['submitted'][0]['seed'] == 0
    assert not errors, errors


def test_custom_dimensions_validate_limits_and_persist_arbitrary_ratio(studio):
    page, frame, data, errors = open_page(studio)
    frame.locator('#prompt-editor').fill('自定义画幅')
    frame.locator('#aspectRatio').select_option('custom')
    frame.locator('#imageWidth').fill('4097')
    frame.locator('#generate').click()
    assert not frame.locator('#imageWidth').evaluate('el=>el.validity.valid')
    assert not data['submitted']
    frame.locator('#imageWidth').fill('4096')
    frame.locator('#imageHeight').fill('64')
    frame.locator('#generate').click()
    assert '1:4～4:1' in frame.locator('#imageHeight').evaluate('el=>el.validationMessage')
    assert not data['submitted']
    frame.locator('#imageWidth').fill('777')
    frame.locator('#imageHeight').fill('555')
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(1)
    assert data['submitted'][0]['size'] == '777x555'
    page.reload()
    expect(frame.locator('#size')).to_have_value('777x555')
    expect(frame.locator('#customSize')).to_be_visible()
    expect(frame.locator('#imageWidth')).to_have_value('777')
    frame.locator('#aspectRatio').select_option('16:9')
    expect(frame.locator('#customSize')).to_be_hidden()
    assert frame.locator('#form').evaluate('el=>el.checkValidity()')
    assert not errors, errors


def test_size_controls_fit_compact_windows(studio):
    page, frame, _, errors = open_page(studio)
    OUT.mkdir(parents=True, exist_ok=True)
    for width, height in [(1280, 720), (874, 892), (560, 720)]:
        page.set_viewport_size({'width': width, 'height': height})
        for custom in [False, True]:
            frame.locator('#aspectRatio').select_option('custom' if custom else '16:9')
            page.screenshot(path=str(OUT / f'{width}x{height}-{"custom" if custom else "preset"}.png'))
            assert frame.locator('body').evaluate('el=>el.scrollWidth<=innerWidth')
            if width > 680:
                for selector in ['#aspectRatio', '#resolution', '#generate', '#imageHeight' if custom else '#seed']:
                    box = frame.locator(selector).bounding_box()
                    assert box and box['y'] >= 0 and box['y'] + box['height'] <= height, (selector, box)
                assert frame.locator('.composer-scroll').evaluate('el=>el.scrollHeight<=el.clientHeight+1')
    assert not errors, errors
