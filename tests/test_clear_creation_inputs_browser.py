"""三页清空当前输入、保留参数/任务快照和迟到上传的浏览器验收。"""
import io
import json
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image
from tests.test_image_studio_viewer_browser import open_page, expect
from tests.test_prompt_policy_browser import H3, PROVIDER

pytest_plugins = ('tests.test_background_submission_browser', 'tests.test_image_studio_viewer_browser')

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/clear-input-validation'


def picture():
    output = io.BytesIO()
    Image.new('RGB', (64, 64), '#719b83').save(output, format='PNG')
    return {'name': 'reference.png', 'mimeType': 'image/png', 'buffer': output.getvalue()}


def test_image_clear_preserves_jobs_parameters_and_clears_saved_prompt(studio):
    current, frame, data, errors = open_page(studio)
    frame.locator('#references').set_input_files(picture())
    expect(frame.locator('#referenceCount')).to_have_text('1 / 20')
    frame.locator('#aspectRatio').select_option('9:16')
    size = frame.locator('#size').input_value()
    frame.locator('#prompt-editor').fill('第一张图片需求')
    frame.locator('#generate').click()
    expect(frame.locator('#progress')).to_be_visible()
    frame.locator('#prompt-editor').fill('下一张草稿')
    frame.locator('#clearInput').click()
    assert frame.locator('#prompt').input_value() == ''
    assert frame.locator('#size').input_value() == size
    expect(frame.locator('#referenceCount')).to_have_text('0 / 20')
    assert len(data['jobs']) == 1 and len(data['submitted'][0]['image']) == 1
    assert current.evaluate("JSON.parse(localStorage.getItem('minimax-image-studio-draft-v1')).prompt") == ''
    frame.locator('#closeProgress').click()
    frame.locator('#prompt-editor').fill('新任务')
    frame.locator('#generate').click()
    expect(frame.locator('#gallery [data-job-id]')).to_have_count(2)
    assert data['submitted'][1]['image'] == []
    OUT.mkdir(parents=True, exist_ok=True)
    frame.locator('.composer-head').screenshot(path=str(OUT / 'image-header.png'))
    assert not errors, errors


def test_image_clear_ignores_late_file_read(studio):
    current, base, _, errors = studio
    current.add_init_script("""const Reader=FileReader;window.FileReader=class extends Reader {
      readAsDataURL(file){setTimeout(()=>super.readAsDataURL(file),300);}
    };""")
    current.goto(base + '/image-studio/')
    current.locator('#references').set_input_files(picture())
    current.locator('#clearInput').click()
    current.wait_for_function("document.querySelector('#referenceHint').textContent.startsWith('可选')")
    expect(current.locator('#referenceCount')).to_have_text('0 / 20')
    assert not errors, errors


def test_video_clear_all_modes_keeps_queued_snapshot(page):
    current, base, errors = page
    current.add_init_script("localStorage.setItem('minimax-assistant-providers', " + json.dumps(json.dumps([PROVIDER])) + ");")
    current.route('**/api/**', lambda route: route.fulfill(json={'items': [], 'jobs': [], 'total': 0}))
    current.goto(base)
    current.wait_for_function('window.__queue')
    current.evaluate('window.__policyH3=' + json.dumps(H3))
    current.locator('.dock [data-target="workbench"]').click()
    current.locator('.reference-editor').fill('已提交的原需求')
    current.locator('.generate').click()
    current.wait_for_function('window.__compiles.length === 1')
    current.locator('[data-work-mode="keyframes"]').click()
    for role in ('first_frame', 'last_frame'):
        with current.expect_file_chooser() as chooser:
            current.locator(f'.add-asset[data-frame-role="{role}"]').click()
        chooser.value.set_files(picture())
    current.locator('[data-work-mode="references"]').click()
    with current.expect_file_chooser() as chooser:
        current.locator('.add-asset').click()
    chooser.value.set_files([picture(), {'name':'clip.mp4','mimeType':'video/mp4','buffer':b'video'},
                            {'name':'voice.wav','mimeType':'audio/wav','buffer':b'audio'}])
    current.locator('.reference-editor').fill('下一条草稿 <Picture 1>')
    current.locator('.duration-input').fill('7')
    current.locator('.clear-creation-input').click()
    assert current.locator('.work-prompt').input_value() == ''
    assert current.locator('.compiled-prompt').input_value() == ''
    expect(current.locator('.asset-grid .filled')).to_have_count(0)
    current.locator('[data-work-mode="keyframes"]').click()
    expect(current.locator('.asset-grid .filled')).to_have_count(0)
    assert current.locator('.duration-input').input_value() == '7'
    assert current.evaluate('window.__queue.rows().length') == 1
    assert current.evaluate("JSON.parse(localStorage.getItem('minimax-workbench-draft')).prompt") == ''
    current.evaluate('window.__finishCompile()')
    current.wait_for_function('window.__payloads.length === 1')
    assert current.locator('.work-prompt').input_value() == ''
    assert current.locator('.compiled-prompt').input_value() == ''
    OUT.mkdir(parents=True, exist_ok=True)
    current.locator('.rail-head').first.screenshot(path=str(OUT / 'video-header.png'))
    assert not errors, errors


def test_clone_clear_ignores_late_upload_and_preserves_jobs(page):
    current, base, errors = page
    pending, methods, submissions = [], [], []
    control = {'fresh': False}
    queued = {'id':'queued','kind':'generate','status':'queued','request':{'user_prompt':'已提交需求'}}

    def api(route):
        path = urlparse(route.request.url).path
        methods.append(route.request.method)
        if path.endswith('/assets') and route.request.method == 'POST':
            if control['fresh']:
                route.fulfill(json={'id':'new-source'})
            else:
                pending.append(route)
        elif path.endswith('/tasks/generate-prepared'):
            submissions.append(route.request.post_data_json)
            route.fulfill(json={'id':'new-job','kind':'generate','status':'queued','request':submissions[-1]})
        else:
            route.fulfill(json={'items': [queued], 'total': 1, 'paused': False,
                'resolutions': ['0.2MP 4:3 - 512x384'], 'settings': {'upscale': False, 'steps': 12}, 'models': {}})

    current.route('**/api/**', api)
    current.goto(base + '/clone-center/index.html')
    current.wait_for_function('window.__cloneState')
    current.evaluate("""() => {
      Object.assign(window.__cloneState, {sourceId:'old',url:'blob:old',name:'old.mp4',duration:5,start:0,end:5,
        backgroundImage:{id:'background'},compiledMaterialDraft:{fingerprint:'old'},
        jobs:[{id:'queued',kind:'generate',status:'queued',request:{user_prompt:'已提交需求'}}]});
      window.__cloneUpdate();
    }""")
    current.locator('#supplement-editor').fill('旧任务草稿 <Video 1>')
    current.locator('#sceneText').evaluate("el => el.value='旧场景'")
    current.locator('#materialFiles').set_input_files(picture())
    current.wait_for_function("document.querySelector('#assetsPanel').dataset.materialCount === '1'")
    current.locator('#clearInput').click()
    assert current.locator('#supplement').input_value() == ''
    assert current.locator('#sceneText').input_value() == ''
    assert current.locator('#lightweightPromptText').input_value() == ''
    assert current.evaluate('window.__cloneState.sourceId') is None
    assert current.evaluate('window.__cloneState.url') == ''
    assert current.evaluate('window.__cloneState.jobs[0].id') == 'queued'
    expect(current.locator('#uploadPlaceholder')).to_be_visible()
    expect(current.locator('#materialSlots .material-card')).to_have_count(0)
    for route in pending:
        route.fulfill(json={'id':'late-image','url':'/late.png'})
    current.wait_for_timeout(100)
    assert current.evaluate('window.__cloneState.materials.length') == 0
    assert current.evaluate('window.__cloneState.sourceId') is None
    assert 'DELETE' not in methods
    control['fresh'] = True
    current.locator('#videoFile').set_input_files(str(ROOT / 'prototypes/clone-center/assets/sample.mp4'))
    current.wait_for_function("window.__cloneState.sourceFile && window.__cloneState.duration > 0")
    assert current.evaluate('window.__cloneState.sourceId') is None
    current.locator('#supplement-editor').fill('新任务需求')
    with current.expect_request('**/api/clone/tasks/generate-prepared'):
        current.locator('#generate').click()
    current.wait_for_function("window.__cloneState.selectedJobId === 'new-job'")
    assert submissions[0]['user_prompt'] == '新任务需求'
    assert submissions[0]['source_id'] == 'new-source'
    assert submissions[0]['reference_images'] == []
    OUT.mkdir(parents=True, exist_ok=True)
    current.locator('#assetsPanel .panelhead').screenshot(path=str(OUT / 'clone-header.png'))
    assert not errors, errors
