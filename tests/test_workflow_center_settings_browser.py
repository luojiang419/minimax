"""真实桌面布局里的三页缓存、下载按钮和窄窗回归。"""
from http.server import ThreadingHTTPServer
from threading import Thread

from tests.test_cloud_h3_browser import Handler, sync_playwright
from playwright.sync_api import expect


BRIDGE = """
<script>
const previousInvoke = window.__TAURI__.core.invoke;
const makeResource = (id,name,bytes) => ({id,name,bytes,version:'测试版本',filename:name+'.safetensors',
  family:'Krea2',category:'图片主模型',downloadable:true,source:'魔塔',urls:['https://example.invalid/a'],
  ready:false,state:'未下载',directory:'F:/模型目录/极长的模型资源目录名称/进一步的模型子目录/用于测试路径完整换行'});
const resources = [makeResource('main','宽窗口中需要完整阅读的模型名称',1000), makeResource('extra','第二个模型',3000),
  {...makeResource('blocked','仅供手动导入的模型',0),downloadable:false,urls:[],source:'原站',
    download_reason:'原站需要登录，自动下载来源待核实。'},
  {...makeResource('local-legacy','失效的本地引用',1000),downloadable:false,external:true,urls:[],path:'F:/原模型/fixture.safetensors'}];
const workflow = {id:'preset',name:'测试组合',type:'图片',family:'Krea2',builtin:true,supported:true,
  main:'main',steps:8,cfg:1,loras:[],missing:['main','extra']};
window.testActions = [];
window.testTasks = {};
window.setTransfer = (id,state,downloaded) => {
  window.testTasks[id] = {id,state,downloaded,total:resources.find(r=>r.id===id).bytes,updated:Date.now()/1000};
};
window.__TAURI__.core.invoke = async (name,args) => {
  if(name==='pick_external_model_path')return 'G:/新位置/fixture.safetensors';
  if(name !== 'workflow_center')return previousInvoke(name,args);
  const {action,ids,id,path} = args.request;
  window.testActions.push({action,ids,id,path});
  if(action==='state'||action==='relink'){
    if(action==='relink'){
      const model=resources.find(r=>r.id===id);model.path=path;model.ready=true;model.state='已下载（外部引用）';
    }
    await new Promise(resolve=>setTimeout(resolve,650));
    const rows=resources.map(r=>({...r,task:window.testTasks[r.id],ready:r.ready||(window.testRemoved!==r.id&&window.testTasks[r.id]?.state==='completed')}));
    const missing=workflow.missing.filter(id=>!rows.find(r=>r.id===id).ready);
    return {resources:rows,workflows:[{...workflow,missing,ready:!missing.length}],
      defaults:{'图片':'','视频':''},settings:{network:'auto',directory:''},model_root:'F:/models'};
  }
  if(action==='queue_downloads'){
    await new Promise(resolve=>setTimeout(resolve,600));
    ids.forEach(id=>window.setTransfer(id,'queued',window.testTasks[id]?.downloaded||0));
  }
  if(action==='pause')window.setTransfer(id,'paused',window.testTasks[id].downloaded);
  return {tasks:window.testTasks,errors:{}};
};
</script>
"""


def assert_pane_layout(pane, *, wide=False):
    assert pane.evaluate('''(pane, wide) => {
        const content = pane.closest('.settings-content');
        const layout = content.closest('.settings-layout');
        const bounds = pane.getBoundingClientRect();
        if (wide && (bounds.width < 1400 || layout.getBoundingClientRect().right - bounds.right > 25)) return false;
        const parts = pane.querySelectorAll('.wc-toolbar, .wc-table-wrap, .wc-composer, .wc-components');
        return content.scrollWidth <= content.clientWidth + 1 &&
            [...parts].every(part => part.scrollWidth <= part.clientWidth + 1);
    }''', wide)


def test_all_settings_use_available_width(tmp_path):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1920, 'height': 1017})
            page.route('**/api/**', lambda route: route.fulfill(json={'items': []}))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('.dock [data-target="settings"]').click()
            nav = page.locator('.settings-nav')
            expect(nav.locator('[data-setting="assistant-models"]')).to_be_attached()
            nav.locator('summary').click()
            groups = nav.locator('[data-setting]').evaluate_all(
                'buttons => buttons.map(button => button.dataset.setting)'
            )
            assert len(groups) == 12
            for width in (1920, 1440, 760, 420, 360):
                page.set_viewport_size({'width': width, 'height': 1017})
                for group in groups:
                    button = nav.locator(f'[data-setting="{group}"]')
                    button.click()
                    expect(button).to_have_attribute('aria-current', 'page')
                    if group == 'cluster':
                        page.locator('.compute-node-dialog-cancel').click()
                    panes = page.locator('.settings-content > .settings-pane.active:visible')
                    assert panes.count() > 0, group
                    for pane in panes.all():
                        assert pane.evaluate('''pane => {
                            const content = pane.parentElement;
                            const layout = content.parentElement;
                            return layout.getBoundingClientRect().right - pane.getBoundingClientRect().right <= 20 &&
                                content.scrollWidth <= content.clientWidth + 1;
                        }'''), (group, width, pane.get_attribute('data-setting-pane'))
                    if group in ('generation', 'app') and width in (1920, 420):
                        page.screenshot(path=str(tmp_path / f'settings-{group}-{width}.png'))

                nav.locator('[data-setting="generation"]').click()
                performance = page.locator('[data-setting-pane="performance"]')
                sections = performance.locator(':scope > .settings-section')
                assert sections.evaluate_all('''([first, second]) =>
                    first.getBoundingClientRect().top === second.getBoundingClientRect().top
                ''') == (width == 1920)
            search = page.get_by_role('searchbox', name='搜索设置项')
            search.fill('F11')
            page.locator('.settings-search-results button').filter(has_text='F11').click()
            expect(nav.locator('[data-setting="app"]')).to_have_attribute('aria-current', 'page')
            expect(page.get_by_role('button', name='启用 F11 全屏')).to_be_in_viewport()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_settings_shared_snapshot_and_inline_download_progress(tmp_path):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1280, 'height': 840})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route('**/api/**', lambda route: route.fulfill(json={'items': [], 'workflows': [], 'defaults': {}}))
            address = f'http://127.0.0.1:{server.server_port}/'

            def install_bridge(route):
                response = route.fetch()
                route.fulfill(response=response, body=response.text().replace('</head>', BRIDGE+'</head>', 1))

            page.route(address, install_bridge)
            page.goto(address)
            page.locator('.dock [data-target="settings"]').click()
            page.locator('summary', has_text='工作流与模型').click()
            page.locator('[data-setting="workflows"]').click()
            expect(page.locator('[data-setting-pane="workflows"]')).to_contain_text('正在读取工作流与模型')
            page.locator('[data-setting="model-composer"]').click()
            page.locator('[data-setting="model-downloads"]').click()
            expect(page.get_by_role('searchbox', name='搜索模型')).to_be_visible()
            assert page.evaluate("window.testActions.filter(r=>r.action==='state').length") == 1
            page.locator('[data-setting="model-composer"]').click()
            expect(page.get_by_role('combobox', name='基础工作流')).to_be_visible()
            composer = page.locator('[data-setting-pane="model-composer"]')
            for width in (1920, 1440, 1050, 760, 550, 420):
                page.set_viewport_size({'width': width, 'height': 960})
                assert_pane_layout(composer, wide=width==1920)
                if width in (1920, 420):
                    assert composer.locator('.wc-composer').first.evaluate('''grid => {
                        const [models, loras] = grid.children;
                        return models.getBoundingClientRect().top === loras.getBoundingClientRect().top;
                    }''') == (width==1920)
                    page.screenshot(path=str(tmp_path/f'workflow-editor-{width}.png'))

            page.locator('[data-setting="workflows"]').click()
            presets = page.locator('[data-setting-pane="workflows"]')
            for width in (1920, 1440, 1050, 760, 550, 420):
                page.set_viewport_size({'width': width, 'height': 960})
                assert_pane_layout(presets, wide=width==1920)
                if width in (1920, 420):
                    page.screenshot(path=str(tmp_path/f'workflow-presets-{width}.png'))
            page.set_viewport_size({'width': 1920, 'height': 960})
            page.locator('[data-setting="generation"]').click()
            assert_pane_layout(page.locator('[data-setting-pane="engine"]'), wide=True)
            page.locator('[data-setting="workflows"]').click()
            button = presets.locator('[data-download-key="workflow:preset"]')
            button.click()
            expect(button).to_have_text('正在提交 0%')
            expect(button).to_have_text('排队中 0%')
            page.evaluate("window.setTransfer('main','downloading',400);window.setTransfer('extra','downloading',1200)")
            expect(button).to_have_text('下载中 40%')
            expect(button).to_have_css('--wc-progress', '40%')
            assert 'linear-gradient' in button.evaluate('b=>getComputedStyle(b).backgroundImage')
            expect(presets).to_have_class('settings-pane active')

            page.locator('[data-setting="model-downloads"]').click()
            models = page.locator('[data-setting-pane="model-downloads"]')
            main = models.locator('[data-resource-id="main"]')
            blocked = models.locator('[data-resource-id="blocked"]')
            expect(main.locator('[data-download-key]')).to_have_text('下载中 40%')
            expect(blocked).to_contain_text('原站需要登录')
            expect(blocked.get_by_role('button', name='导入本地文件')).to_be_enabled()
            expect(blocked.get_by_role('button', name='下载', exact=True)).to_have_count(0)
            legacy = models.locator('[data-resource-id="local-legacy"]')
            legacy.get_by_role('button',name='定位原文件').click()
            expect(legacy).to_contain_text('G:/新位置/fixture.safetensors')
            assert page.evaluate("window.testActions.filter(r=>r.action==='relink').map(r=>[r.id,r.path])") == [
                ['local-legacy','G:/新位置/fixture.safetensors'],
            ]
            for width in (1920, 1440, 1280, 1050, 760, 550, 420):
                page.set_viewport_size({'width': width, 'height': 960})
                assert_pane_layout(models, wide=width==1920)
                expect(main.get_by_role('button', name='暂停')).to_be_visible()
                if width == 1920:
                    assert main.locator('.wc-location').evaluate('cell=>cell.clientWidth>=300')
                if width in (1920, 420):
                    page.screenshot(path=str(tmp_path/f'model-resources-{width}.png'))

            main.get_by_role('button', name='暂停').click()
            expect(main.locator('[data-download-key]')).to_have_text('继续下载 40%')
            main.locator('[data-download-key]').click()
            expect(main.locator('[data-download-key]')).to_have_text('排队中 40%')
            page.evaluate("window.setTransfer('main','completed',1000);window.setTransfer('extra','paused',1200)")
            expect(main.locator('[data-download-key]')).to_have_text('已完成 100%')
            extra = models.locator('[data-resource-id="extra"]')
            extra.get_by_role('checkbox').check()
            batch = models.locator('[data-download-key="batch"]')
            batch.click()
            expect(batch).to_have_text('排队中 40%')
            page.evaluate("window.setTransfer('extra','verifying',3000)")
            expect(batch).to_have_text('校验中 100%')
            page.evaluate("window.setTransfer('extra','completed',3000)")
            expect(batch).to_have_text('已完成 100%')
            page.evaluate("window.testRemoved='main'")
            models.get_by_role('button', name='刷新').click()
            expect(main.locator('[data-download-key]')).to_have_text('下载')
            expect(main.locator('[data-download-key]')).to_be_enabled()
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
