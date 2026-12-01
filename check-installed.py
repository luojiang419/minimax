import json, sys, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

root = Path('F:/app/minimax')
ports=json.loads((root/'outputs/runtime/service-endpoints.json').read_bytes())
base='http://127.0.0.1:'+str(ports['web_port'])
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def get(path):
    return opener.open(base+path,timeout=8).read()
assert '/api/workbench/workflow-lora' in json.loads(get('/openapi.json'))['paths']
js=get('/assets/studio/workflow-center.js')
assert js == (root/'web/studio/workflow-center.js').read_bytes()
with sync_playwright() as p:
    browser=p.chromium.launch(channel='msedge',headless=True)
    page=browser.new_page()
    page.goto(base,wait_until='domcontentloaded',timeout=30000)
    page.wait_for_function('window.MinimaxBrowser?.canManage === true')
    page.wait_for_load_state('networkidle',timeout=15000)
    page.locator('.dock [data-target="settings"]').click(timeout=15000)
    section=page.locator('.settings-nav [data-setting="model-composer"]')
    if not section.is_visible():
        page.locator('summary',has_text='工作流与模型').click(timeout=8000)
    section.click()
    with page.expect_file_chooser(timeout=8000) as pending:
        page.get_by_role('button',name='＋ 添加 LoRA / 拖入文件').click()
    assert pending.value.is_multiple() is False
    expect(page.locator('dialog[open]')).to_have_count(0)
    print('Browser file chooser opened, no location dialog. Web assets matched, upload route present. '+base)
    browser.close()
