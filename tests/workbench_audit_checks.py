"""功能清查回归：真实前端，隔离数据库；生成提交和外部 AI 用边界替身。"""
import time
from dataclasses import asdict
from pathlib import Path


def run_audit(page, fixture, reference):
    from app.jobs import Job
    page.reload()
    result = {}
    page.locator('.dock [data-target="overview"]').click()
    page.locator('[data-quick-mode="keyframes"]').click()
    assert page.locator('[data-work-mode="keyframes"]').get_attribute('aria-pressed') == 'true'
    page.locator('.dock [data-target="overview"]').click()
    page.locator('.quick-open-output').click()
    page.wait_for_function("window.__commands.includes('open_generated_directory')")
    page.locator('.quick-performance').click()
    assert page.locator('[data-setting-pane="performance"]').is_visible()
    page.evaluate('window.__failSettings = true')
    page.locator('.performance-default-steps').fill('16')
    page.locator('.performance-default-steps').press('Tab')
    page.wait_for_function("document.querySelector('.performance-settings-state').textContent.includes('测试保存失败')")
    result['quick_actions_and_setting_failure'] = True

    page.locator('.dock [data-target="workbench"]').click()
    assert page.locator('.preview-title').inner_text() == 'Minimax H3 导演工作台'
    assert page.locator('.preview-message').inner_text() == '开始创造你的想法'
    assert not page.locator('.preview-media').is_visible()
    page.screenshot(path=str(Path(__file__).resolve().parents[1] / '.tmp/workbench-performance/welcome.png'))
    page.locator('.task-card.can-preview').first.click()
    page.wait_for_function("document.querySelector('.preview-media').currentTime > 0")
    assert not page.locator('.preview-copy').is_visible()
    assert not page.locator('.preview-copy .play').is_visible()
    page.screenshot(path=str(Path(__file__).resolve().parents[1] / '.tmp/workbench-performance/historical-preview.png'))
    result['historical_preview_has_no_overlay'] = True
    page.locator('.duration-input').fill('6')
    assert page.locator('.frames-output').inner_text().startswith('158 帧')
    page.locator('.seed-input').evaluate("el=>{el.value='0';el.dispatchEvent(new Event('input',{bubbles:true}));}")
    page.locator('.reference-editor').fill('草稿恢复验收')
    page.evaluate("localStorage.setItem('minimax-current-job', 'job-250')")
    page.reload()
    page.wait_for_function("document.querySelector('.work-prompt').value === '草稿恢复验收'")
    assert page.locator('.duration-input').input_value() == '6'
    assert page.locator('.seed-input').input_value() == '0'
    assert page.locator('[data-work-mode="keyframes"]').get_attribute('aria-pressed') == 'true'
    page.locator('.refresh-tasks').click()
    assert page.locator('.preview-title').inner_text() == 'Minimax H3 导演工作台'
    assert not page.locator('.preview-media').get_attribute('src')
    result['draft_restore_and_frame_alignment'] = True

    submitted = []
    job = Job(id='audit-submission', status='queued', prompt='草稿恢复验收', duration=6, seed=0, steps=12, resolution='0.2MP 16:9 - 608x352')
    def submit(route):
        submitted.append(route.request.post_data_buffer)
        fixture.manager._jobs[job.id] = job
        fixture.store.save(asdict(job))
        route.fulfill(json=asdict(job))
    page.route('**/api/preflight', lambda route: route.fulfill(json={'ok':True, 'summary':'隔离预检通过'}))
    page.route('**/api/generate-upload', submit)
    page.locator('[data-work-mode="references"]').click()
    page.locator('.reference-editor').fill('integrated_multimodal_description: [Shot 1] A cat walks toward the window.\noverall_soundscape: Footsteps.\nnon_diegetic_music: N/A')
    page.evaluate("document.querySelector('.generate').click(); document.querySelector('.generate').click()")
    page.wait_for_function("!document.querySelector('.generate').disabled && localStorage.getItem('minimax-current-job') === 'audit-submission'")
    assert len(submitted) == 1
    assert b'name="mode"\r\n\r\nkeyframes' in submitted[0]
    assert page.locator('[data-work-mode="keyframes"]').get_attribute('aria-pressed') == 'true'
    assert b'name="seed"\r\n\r\n0' in submitted[0]
    job.status = 'running'; job.message = '真实阶段消息'; job.started_at = time.time()-5
    fixture.store.save(asdict(job))
    page.locator('.refresh-tasks').click()
    page.wait_for_function("document.querySelector('.preview-title').textContent === '正在生成'")
    assert '真实阶段消息' in page.locator('.preview-message').inner_text()
    assert page.locator('.preview-copy').is_visible()
    assert page.locator('.preview-spinner').is_visible()
    assert page.locator('.preview-tip').is_visible()
    assert not page.locator('.preview-media').is_visible()
    assert not page.locator('.preview-copy .play').is_visible()
    page.locator('[data-job-id="job-250"]').click()
    page.wait_for_function("document.querySelector('.preview-media').currentTime > 0")
    page.locator('[data-job-id="audit-submission"]').click()
    assert page.locator('.preview-spinner').is_visible()
    assert page.locator('[data-job-id="audit-submission"]').evaluate("e => e.classList.contains('selected')")
    tip = page.locator('.preview-tip').inner_text()
    page.wait_for_function("previous => document.querySelector('.preview-tip').textContent !== previous", arg=tip)
    page.screenshot(path=str(Path(__file__).resolve().parents[1] / '.tmp/workbench-performance/selected-running-task.png'))
    result['running_task_selection_and_rotating_tips'] = True
    job.status = 'done'; job.output = '/outputs/clip_051.mp4'; job.completed_at = time.time()
    fixture.store.save(asdict(job))
    page.locator('.refresh-tasks').click()
    page.wait_for_function("document.querySelector('.preview-media').getAttribute('src')?.endsWith('clip_051.mp4') && !document.querySelector('.preview-media').hidden")
    page.wait_for_function("document.querySelector('.preview-media').videoWidth > 0")
    page.wait_for_function("document.querySelector('.preview-media').currentTime > 0")
    assert page.locator('.preview-media').is_visible()
    assert not page.locator('.preview-copy').is_visible()
    assert not page.locator('.preview-spinner').is_visible()
    assert not page.locator('.preview').evaluate("e => e.classList.contains('is-loading')")
    assert page.locator('.mode-output').count() == 0
    canvas_box = page.locator('.canvas').bounding_box()
    controls_box = page.locator('.canvas-controls').bounding_box()
    assert page.locator('.preview-download').count() == 0
    assert page.locator('.seed-input').is_hidden()
    assert controls_box['x'] >= canvas_box['x'] and controls_box['x'] + controls_box['width'] <= canvas_box['x'] + canvas_box['width']
    parameter_tops = page.locator('.canvas-parameter').evaluate_all("nodes => nodes.map(node => Math.round(node.getBoundingClientRect().top))")
    assert len(set(parameter_tops)) == 1
    page.locator('[data-job-id="audit-submission"] .task-menu-trigger').click()
    menu_labels = page.locator('.task-menu-panel button').all_text_contents()
    assert menu_labels[:4] == ['重新编辑', '复制提示词', '下载视频', '删除视频']
    page.screenshot(path=str(Path(__file__).resolve().parents[1] / '.tmp/workbench-performance/task-menu.png'))
    page.keyboard.press('Escape')
    page.screenshot(path=str(Path(__file__).resolve().parents[1] / '.tmp/workbench-performance/completed-preview.png'))
    result['single_submission_and_completion_preview'] = True

    work = {**asdict(job), 'id':'audit-work', 'filename':'clip_051.mp4', 'first_frame':'h3_refs/audit.jpg', 'prompt':'恢复原图', 'seed':0}
    page.route('**/api/works/page?**', lambda route: route.fulfill(json={'items':[work], 'total':1, 'offset':0, 'limit':100}))
    page.route('**/api/reference-input/**', lambda route: route.fulfill(body=reference.read_bytes(), content_type='image/jpeg'))
    page.locator('.dock [data-target="works"]').click()
    page.locator('.refresh-works').click()
    page.wait_for_function("document.querySelectorAll('.work-card').length === 1")
    page.locator('.work-card button', has_text='重新编辑').click()
    page.wait_for_function("document.querySelector('.work-prompt').value === '恢复原图'")
    assert page.locator('.seed-input').input_value() == '0'
    page.wait_for_function("document.querySelector('.reference-asset[data-frame-role=first_frame] img')?.naturalWidth > 0")
    assert page.locator('.resolution-select').input_value() == work['resolution']
    page.locator('.dock [data-target="works"]').click()
    url_before = page.url
    page.locator('.work-card button', has_text='下载').click()
    page.wait_for_function("window.__commands.includes('download_work')")
    assert page.url == url_before
    result['reedit_restores_assets_and_download_preserves_app'] = True

    page.locator('.dock [data-target="workbench"]').click()
    page.evaluate("const p={id:'audit-provider',enabled:true,defaultModel:'test-model',baseUrl:'http://127.0.0.1:1/v1',apiType:'OpenAI Responses API'}; localStorage.setItem('minimax-assistant-provider',JSON.stringify(p)); localStorage.setItem('minimax-assistant-providers',JSON.stringify([p]));")
    page.locator('.reference-editor').fill('')
    assert page.locator('.optimize-prompt').inner_text() == '智能创作'
    page.locator('.optimize-prompt').click()
    page.wait_for_function("!document.querySelector('.optimize-prompt').disabled && document.querySelector('.compiled-prompt').value.includes('integrated_multimodal_description:')")
    creative_request = page.evaluate("window.__lastOptimizeRequest")
    assert creative_request['prompt'] == ''
    assert creative_request['images'][0]['tag'] == '<Picture 1>'
    assert creative_request['images'][0]['dataUrl'].startswith('data:image/jpeg;base64,')
    result['smart_creation_sends_ordered_image'] = True
    page.locator('.reference-editor').fill('图1的猫走路')
    page.locator('.generate').click()
    page.wait_for_function("document.querySelector('.generate').disabled")
    page.wait_for_function("!document.querySelector('.generate').disabled")
    assert len(submitted) == 2
    assert b'name="prompt"\r\n\r\nFor the target video' in submitted[-1]
    assert '图1的猫走路'.encode() in submitted[-1]
    assert page.locator('.work-prompt').input_value() == '图1的猫走路'
    assert page.locator('.compiled-prompt').input_value().startswith('For the target video')
    assert page.evaluate("window.__lastOptimizeRequest.prompt") == '<Picture 1>的猫走路'
    result['natural_brief_auto_compiles_before_submit'] = True
    page.locator('.reference-editor').fill('一只猫走过')
    page.locator('.optimize-prompt').click()
    page.wait_for_function("!document.querySelector('.optimize-prompt').disabled && document.querySelector('.compiled-prompt').value.includes('integrated_multimodal_description:')")
    page.locator('.optimize-prompt').click()
    page.locator('.reference-editor').fill('优化期间的新编辑')
    page.wait_for_function("document.querySelector('.workbench-subtitle').textContent.includes('期间需求')")
    assert page.locator('.work-prompt').input_value() == '优化期间的新编辑'
    result['optimization_and_edit_race'] = True
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant"]').click()
    for name in ('接口一', '接口二'):
        page.locator('.add-provider').click()
        page.locator('.provider-config-name').fill(name)
        page.locator('.provider-base-url').fill('http://127.0.0.1:1/v1')
        page.locator('.provider-api-key').fill('test-only-key')
        page.locator('.save-provider').click()
        page.wait_for_function("document.querySelector('.provider-state').textContent === '配置已保存'")
    saved = page.evaluate("JSON.parse(localStorage.getItem('minimax-assistant-providers'))")
    assert len(saved) == 3
    assert saved[-1]['encryptedKey'] == 'encrypted-test-only'
    assert all('apiKey' not in item for item in saved)
    page.evaluate("const p=JSON.parse(localStorage.getItem('minimax-assistant-providers')); p[0].defaultModel='fail-model'; localStorage.setItem('minimax-assistant-providers',JSON.stringify(p));")
    page.locator('.dock [data-target="workbench"]').click()
    before = page.evaluate("window.__commands.filter(x=>x==='optimize_assistant_prompt').length")
    page.locator('.optimize-prompt').click()
    page.wait_for_function("!document.querySelector('.optimize-prompt').disabled && document.querySelector('.compiled-prompt').value.includes('integrated_multimodal_description:')")
    assert page.evaluate("window.__commands.filter(x=>x==='optimize_assistant_prompt').length") == before+2
    result['multiple_providers_encrypted_save_and_fallback'] = True
    page.locator('[data-work-mode="references"]').click()
    while page.locator('.reference-asset .asset-remove').count():
        page.locator('.reference-asset .asset-remove').first.click()
    page.locator('.asset-file-input').set_input_files(str(fixture.root / 'sample.mp4'))
    page.wait_for_function("document.querySelector('.asset-summary').textContent.includes('视频 1/3')")
    page.locator('.reference-editor').fill('参考视频1的行走动作')
    page.locator('.optimize-prompt').click()
    page.wait_for_function("!document.querySelector('.optimize-prompt').disabled && document.querySelector('.compiled-prompt').value.startsWith('subject_definitions:')")
    video_request = page.evaluate("window.__lastOptimizeRequest")
    assert video_request['prompt'] == '<Video 1>的行走动作'
    assert len(video_request['videoFrames']) == 3
    assert all(frame['tag'] == '<Video 1>' and frame['dataUrl'].startswith('data:image/jpeg;base64,') for frame in video_request['videoFrames'])
    assert [frame['timeSeconds'] for frame in video_request['videoFrames']] == sorted(frame['timeSeconds'] for frame in video_request['videoFrames'])
    result['reference_video_sends_timed_real_frames'] = True
    page.screenshot(path=str(fixture.root / 'audit.png'))
    page.unroute('**/api/works/page?**')
    page.unroute('**/api/reference-input/**')
    page.unroute('**/api/preflight')
    page.unroute('**/api/generate-upload')
    failed = Job(id='audit-failed', status='error', error='测试失败')
    fixture.manager._jobs[failed.id] = failed
    fixture.store.save(asdict(failed))
    missing = Job(id='audit-missing-output', status='done', output='/outputs/deleted-video.mp4')
    fixture.manager._jobs[missing.id] = missing
    fixture.store.save(asdict(missing))
    page.reload()
    page.wait_for_selector('[data-job-id="audit-failed"]')
    page.wait_for_selector('[data-job-id="audit-missing-output"]')
    page.route('**/api/job-history/failed', lambda route: route.fulfill(status=503, json={'detail':'测试清理失败'}))
    page.locator('.clear-failed-tasks').click()
    page.wait_for_function("document.querySelector('.task-cleanup-status').textContent.includes('测试清理失败')")
    assert page.locator('[data-job-id="audit-failed"]').count() == 1
    assert page.locator('.clear-failed-tasks').is_enabled()
    page.unroute('**/api/job-history/failed')
    page.locator('.clear-failed-tasks').click()
    page.wait_for_function("document.querySelector('.task-cleanup-status').textContent.startsWith('已清理 ')")
    cleaned_count = int(page.locator('.task-cleanup-status').inner_text().split()[1])
    assert cleaned_count >= 2
    page.wait_for_selector('[data-job-id="audit-failed"]', state='detached')
    page.wait_for_selector('[data-job-id="audit-missing-output"]', state='detached')
    assert fixture.manager.get(failed.id) is None
    assert fixture.manager.get(missing.id) is None
    page.locator('.clear-failed-tasks').click()
    page.wait_for_function("document.querySelector('.task-cleanup-status').textContent === '没有需要清理的异常任务'")
    page.screenshot(path=str(Path(__file__).resolve().parents[1] / '.tmp/workbench-performance/cleanup-failed.png'))
    result['clear_failed_tasks_and_retry'] = True
    return result
