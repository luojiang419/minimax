"""模式往返后按当前编辑条件更新生成按钮，不调用生成模型。"""
import pytest

from playwright.sync_api import expect
from tests.test_background_submission_browser import page as mode_page


def prepare_creation_page(current,base):
    current.add_init_script('''(()=>{
      let bridge;
      Object.defineProperty(window,'__TAURI__',{configurable:true,get:()=>bridge,set:value=>{
        bridge=value;const invoke=value.core.invoke;
        value.core.invoke=(command,args)=>command==='get_assistant_settings'
          ? Promise.resolve({enabled:false}) : invoke(command,args);
      }});
    })();''')
    current.route('**/api/**', lambda route: route.fulfill(json={'jobs': [], 'items': [], 'total': 0}))
    current.goto(base)
    current.wait_for_function('window.__queue')
    current.locator('.dock [data-target=workbench]').click()


@pytest.mark.parametrize('via_batch', [False, True])
def test_invalid_advanced_draft_does_not_disable_simple_generation(mode_page, via_batch):
    current, base, errors = mode_page
    prepare_creation_page(current,base)
    modes = current.locator('.editor-mode-slot [data-ie-scope=video]')
    generate = current.locator('.generate')
    original = generate.element_handle()
    expect(generate).to_be_enabled()
    modes.locator('[data-ie-mode=segments]').click()
    expect(generate).to_be_disabled()
    if via_batch:
        modes.locator('[data-ie-mode=batch]').click()
        expect(current.locator('.batch-task-demo [data-bt-generate]')).to_be_disabled()
    modes.locator('[data-ie-mode=single]').click()
    expect(generate).to_be_enabled()
    expect(generate).to_have_text('开始生成')
    assert not generate.get_attribute('title')
    assert original.evaluate('el=>el===document.querySelector(".generate")')
    # 简洁创作不应被隐藏的无效分段阻止；切回进阶仍执行分段校验。
    current.locator('.prompt-editor-wrap .reference-editor').fill('雨后森林里一只小鹿慢慢走过')
    modes.locator('[data-ie-mode=segments]').click()
    expect(generate).to_be_disabled()
    current.locator('.ie-prompt-label .reference-editor').fill('小鹿抬头望向镜头')
    expect(generate).to_be_enabled()
    modes.locator('[data-ie-mode=single]').click()
    for target in ['batch', 'segments', 'single', 'segments', 'batch', 'single']:
        modes.locator(f'[data-ie-mode={target}]').click()
        if target == 'batch':
            expect(current.locator('.batch-task-demo [data-bt-generate]')).to_be_disabled()
        else:
            expect(generate).to_be_enabled()
    # 提交进行中即使切换模式也必须继续防重复点击。
    current.evaluate('''()=>{
      const add=window.__queue.add.bind(window.__queue);
      window.__queue.add=(...args)=>new Promise((resolve,reject)=>{
        window.__releaseSubmission=()=>add(...args).then(resolve,reject);
      });
    }''')
    generate.click()
    current.wait_for_function('typeof window.__releaseSubmission==="function"')
    for target in ['segments', 'single', 'batch', 'single']:
        modes.locator(f'[data-ie-mode={target}]').click()
        expect(generate).to_be_disabled()
    if via_batch:
        modes.locator('[data-ie-mode=segments]').click()
        current.locator('.ie-prompt-label .reference-editor').fill('')
    current.evaluate('window.__releaseSubmission()')
    current.wait_for_function('window.__payloads.length===1')
    if via_batch:
        expect(generate).to_be_disabled()
        modes.locator('[data-ie-mode=single]').click()
    expect(generate).to_be_enabled()
    # 点击应进入现有提交前校验，不能只有外观恢复。
    current.locator('.prompt-editor-wrap .reference-editor').fill('')
    generate.click()
    expect(current.locator('.preview-title')).to_have_text('无法提交')
    assert not errors, errors


def test_source_free_multisegment_plan_submits_once_to_real_frontend_queue(mode_page):
    current,base,errors=mode_page
    import json
    current.add_init_script("localStorage.setItem('minimax.interval-receipt.video',"+json.dumps(json.dumps({'id':'old-batch','base':base,'created_at':1}))+');')
    prepare_creation_page(current,base)
    current.route('**/api/clone/interval-batches/old-batch',lambda route:route.fulfill(json={
        'id':'old-batch','status':'done','message':'上一轮原片完成','plan':{'jobs':[]},
        'result':{'video':'/outputs/old-source.mp4'},'children':[],
    }))
    current.locator('.ie-recent-batch').click()
    expect(current.locator('.ie-batch-status')).to_contain_text('上一轮原片完成')
    current.locator('.ie-generation-dialog [data-ie-close]').last.click()
    current.locator('.duration-input').fill('4')
    current.locator('.editor-mode-slot [data-ie-scope=video] [data-ie-mode=segments]').click()
    current.locator('.ie-prompt-label .reference-editor').fill('小鸟站在木桌上转头')
    current.locator('[data-ie-add]').click()
    current.locator('.ie-prompt-label .reference-editor').fill('小鸟轻轻扇动翅膀')
    current.locator('.generate').click()
    dialog=current.locator('.ie-generation-dialog')
    expect(dialog).to_contain_text('2 个区间')
    expect(dialog).to_contain_text('视频生成请求 · 1 次 · 4.00 秒')
    expect(dialog.locator('.ie-batch-result')).to_have_count(0)
    expect(dialog.locator('.ie-batch-status')).not_to_contain_text('上一轮原片完成')
    start=dialog.locator('.ie-start-batch')
    expect(start).to_be_enabled()
    start.click()
    expect(dialog.locator('.ie-batch-status')).to_contain_text('已加入生成任务')
    expect(start).to_be_disabled()
    current.wait_for_function('window.__payloads.length===1')
    payload=current.evaluate('window.__payloads[0]')
    assert payload['duration']==4
    prompt=payload['content'][0]['text']
    assert '0.000–2.000 秒' in prompt and '2.000–4.000 秒' in prompt
    assert '小鸟站在木桌上转头' in prompt and '小鸟轻轻扇动翅膀' in prompt
    dialog.locator('[data-ie-close]').last.click()
    current.locator('.editor-mode-slot [data-ie-scope=video] [data-ie-mode=single]').click()
    expect(current.locator('.generate')).to_be_enabled()
    assert not errors,errors
