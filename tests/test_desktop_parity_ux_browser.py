"""本地创作交互：多选边界、快捷提交、提示词复制及取消后的队列推进。"""
import time
from pathlib import Path

from tests.test_image_studio_viewer_browser import expect, image, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


def test_range_selection_limit_clear_and_polling_preserve_choice(studio):
    _page, _, data, errors = studio
    data['images'] = [image(str(index), 200-index) for index in range(12)]
    _page, frame, _, _ = open_page(studio)
    cards = frame.locator('#gallery [data-image-id]')
    cards.nth(3).click(modifiers=['Shift'])
    expect(frame.locator('#selectionCount')).to_have_text('已选 4 / 9 张')
    cards.nth(10).click(modifiers=['Shift'])
    expect(frame.locator('#selectionCount')).to_have_text('已选 4 / 9 张')
    expect(frame.locator('#notice')).to_contain_text('最多 9 张')
    frame.locator('#refresh').click()
    expect(frame.locator('#gallery [aria-pressed="true"]')).to_have_count(4)
    frame.locator('#clearSelection').click()
    expect(frame.locator('#selectionCount')).to_have_text('已选 0 / 9 张')
    expect(frame.locator('#useVideo')).to_be_disabled()
    expect(frame.locator('#preview')).to_be_visible()
    assert not errors, errors


def test_keyboard_submission_and_prompt_copy_do_not_overwrite_next_draft(studio):
    page, _, data, errors = studio
    data['images'][0].update(raw_prompt='原始需求', optimized_prompt='优化后的需求',
                            generation_prompt='实际图片提示词')
    page, frame, _, _ = open_page(studio)
    frame.locator('#viewPrompt').click()
    page.evaluate("navigator.clipboard.writeText=async text=>{window.copiedPrompt=text}")
    frame.locator('[data-copy-prompt="optimizedPromptView"]').click()
    assert page.evaluate('window.copiedPrompt') == '优化后的需求'
    frame.locator('#closePromptDialog').click()
    frame.locator('#prompt-editor').fill('快捷提交第一条')
    frame.locator('#prompt-editor').press('Control+Enter')
    expect(frame.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    frame.locator('#prompt-editor').fill('继续准备第二条')
    frame.locator('#refresh').click()
    expect(frame.locator('#prompt')).to_have_value('继续准备第二条')
    assert len(data['submitted']) == 1
    assert data['submitted'][0]['prompt'] == '快捷提交第一条'
    assert data['submitted'][0]['optimize_prompt'] is True
    assert not errors, errors


def test_canceling_material_upload_releases_queue_before_server_response(studio):
    page, base, _, errors = studio
    page.goto(base+'/image-studio/')
    held = []
    page.route('**/slow-upload', lambda route: held.append(route))
    page.evaluate("""async () => {
      const {SubmissionQueue}=await import('/desktop/submission-queue.js');
      const {uploadJson}=await import('/desktop/media-upload.js');
      window.done=[];
      window.cancelQueue=new SubmissionQueue('cancel-ux-test',async(data,context)=>{
        await context.stage('uploading','上传素材');
        if(data.slow)await uploadJson('/slow-upload',{body:'material',signal:context.signal});
        return data.name;
      },()=>{},(_item,result)=>window.done.push(result));
      await cancelQueue.add({name:'取消的任务',slow:true});
      await cancelQueue.add({name:'下一条任务'});
    }""")
    page.wait_for_function("window.cancelQueue.items[0]?.phase==='uploading'")
    deadline = time.monotonic()+5
    while not held and time.monotonic()<deadline:
        page.wait_for_timeout(50)
    assert held
    page.evaluate('cancelQueue.cancel(cancelQueue.items[0].id)')
    page.wait_for_function("window.done.includes('下一条任务')", timeout=5000)
    assert page.evaluate('window.done') == ['下一条任务']
    held[0].abort()
    assert not errors, errors


def test_embedded_image_initial_requests_use_selected_node(studio):
    page, base, _, errors = studio
    requests = []

    def node(route):
        requests.append(route.request.url)
        path = route.request.url.rsplit('/', 1)[-1]
        route.fulfill(json={'ready': True, 'jobs': [], 'images': []} if path == 'status'
                      else {path: []}, headers={'Access-Control-Allow-Origin': '*'})

    page.route('http://selected-node.invalid/api/**', node)
    page.goto(base+'/desktop/image-studio/index.html?embedded=1&apiBase=http%3A%2F%2Fselected-node.invalid')
    expect(page.locator('#backendStatus')).to_have_text('模型已就绪')
    assert len(requests) >= 3
    assert all(url.startswith('http://selected-node.invalid/') for url in requests)
    assert not errors, errors


def test_selection_toolbar_and_composer_remain_visible_at_desktop_sizes(studio):
    page, frame, _, errors = open_page(studio)
    output = Path(__file__).resolve().parents[1]/'outputs/desktop-parity-183'
    output.mkdir(parents=True, exist_ok=True)
    for width, height in ((1280, 820), (960, 640)):
        page.set_viewport_size({'width': width, 'height': height})
        frame.locator('#prompt-editor').fill('连续创作与多图参考')
        expect(frame.locator('#generate')).to_be_visible()
        expect(frame.locator('#selectionCount')).to_be_visible()
        assert frame.locator('#gallery').evaluate('(el)=>el.clientHeight') >= 40
        assert frame.evaluate('document.documentElement.scrollWidth <= innerWidth')
        if height >= 820:
            assert frame.evaluate("document.querySelector('.transparent-setting').getBoundingClientRect().bottom <= document.querySelector('.composer-scroll').getBoundingClientRect().bottom")
        page.screenshot(path=str(output/f'image-{width}x{height}.png'))
    assert not errors, errors
