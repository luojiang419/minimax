"""实际图片创作页面：模型选择、草稿、请求和历史回填。"""
from tests.test_image_studio_viewer_browser import expect, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


def test_krea_model_dropdown_draft_submission_and_history_restore(studio):
    page, frame, data, errors = open_page(studio)
    frame.locator('#imageModel').select_option('krea2')
    expect(frame.locator('#steps')).to_have_value('8')
    frame.locator('#prompt-editor').fill('Krea2 的雨后街道')
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_have_count(1)
    assert data['submitted'][0]['model'] == 'krea2'
    assert data['submitted'][0]['steps'] == 8
    page.reload()
    expect(frame.locator('#imageModel')).to_have_value('krea2')
    # 历史记录没有模型字段时兼容旧 Qwen 作品。
    frame.locator('#gallery [data-image-id]').first.click()
    frame.locator('#useReference').click()
    expect(frame.locator('#imageModel')).to_have_value('qwen-image-2.1')
    assert not errors, errors
