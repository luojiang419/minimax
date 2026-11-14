"""模式往返后按当前编辑条件更新生成按钮，不调用生成模型。"""
import pytest

from playwright.sync_api import expect
from tests.test_background_submission_browser import page as mode_page


@pytest.mark.parametrize('via_batch', [False, True])
def test_invalid_advanced_draft_does_not_disable_simple_generation(mode_page, via_batch):
    current, base, errors = mode_page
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
