"""使用正式设置页面及模块验证路径选择、自动识别、保存与错误恢复。"""
import json
import re
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.topaz_parameters import TOPAZ_PARAMETER_DEFAULTS, TOPAZ_PARAMETER_FIELDS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright  # noqa: E402 -- 兼容独立界面测试依赖目录

BRIDGE = '''<script type="module">
import {bindUpscaleSettings} from '/upscale-settings.js';
const root=document.querySelector('#minimax-plan');
window.__commands=[];window.__saved=null;window.__pick='D:/Topaz';
const parameterDefaults=__TOPAZ_PARAMETER_DEFAULTS__;
const parameterFields=__TOPAZ_PARAMETER_FIELDS__;
const settings={engine:'realesrgan',topaz_path:'',topaz_model:'prob-4',topaz_parameters:{...parameterDefaults},
  ...JSON.parse(localStorage.getItem('test-saved-upscale-settings')||'{}')};
const invoke=async(command,args={})=>{
  window.__commands.push(command);
  if(command==='pick_topaz_directory') return window.__pick;
  if(command==='save_upscale_settings') {
    if(window.__saveError) throw new Error('测试：配置暂时无法写入');
    Object.assign(settings,args.settings); window.__saved=structuredClone(settings);
    localStorage.setItem('test-saved-upscale-settings',JSON.stringify(settings));
  }
  const invalid=(args.path??settings.topaz_path).includes('missing');
  return {settings:{...settings},parameter_fields:parameterFields,parameter_defaults:parameterDefaults,topaz:{ready:!invalid,version:'1.7.1',install_dir:'D:/Topaz',error:invalid?'未检测到 Topaz Video AI':''},
    models:invalid?[]:[{id:'prob-4',name:'Proteus 4',description:'通用精细增强'},{id:'amq-13',name:'Artemis MQ 13',description:'中等质量素材'}],preferred_model:'prob-4',
    dlss:{installed:true,message:'DLSS 5 本地组件已安装'},
    starlight:{detected:true,supported:false,message:'已检测到星光 2.6 定义。星光使用独立 NeuroServer 流程，当前适配仅支持经典模型；星光请在 Topaz 客户端中处理。'}};
};
root.querySelectorAll('.page').forEach(p=>p.classList.toggle('active',p.dataset.page==='settings'));
root.querySelectorAll('[data-setting-pane]').forEach(p=>p.classList.toggle('active',p.dataset.settingPane==='upscale'));
const ui=bindUpscaleSettings(root,invoke); await ui.load();window.__ready=true;
</script>'''
BRIDGE = BRIDGE.replace('__TOPAZ_PARAMETER_DEFAULTS__', json.dumps(TOPAZ_PARAMETER_DEFAULTS, ensure_ascii=False)).replace(
    '__TOPAZ_PARAMETER_FIELDS__', json.dumps(TOPAZ_PARAMETER_FIELDS, ensure_ascii=False))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'desktop-workbench/src'), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path == '/':
            html = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
            html = re.sub(r'<script type="module" src="\./(?:demo-runtime|updater-ui)\.js[^>]*></script>', '', html)
            data = html.replace('</body>', BRIDGE + '</body>').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def test_topaz_settings_browser():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    output = ROOT / 'outputs/topaz-validation'
    output.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('window.__ready')
            expect(page.locator('.upscale-settings-state')).to_have_text('Topaz 已就绪')
            expect(page.locator('.upscale-engine')).to_have_value('realesrgan')
            page.locator('.upscale-engine').select_option('topaz')
            page.locator('.topaz-pick').click()
            expect(page.locator('.topaz-path')).to_have_value('D:/Topaz')
            page.locator('.topaz-model').select_option('amq-13')
            page.locator('.upscale-save').click()
            expect(page.locator('.upscale-settings-state')).to_have_text('已保存 · Topaz 2×')
            assert page.evaluate('window.__saved') == {'engine': 'topaz', 'auto_upscale': False, 'topaz_path': 'D:/Topaz', 'topaz_model': 'amq-13', 'topaz_parameters': TOPAZ_PARAMETER_DEFAULTS}
            page.locator('.topaz-parameters-open').click()
            dialog = page.locator('.topaz-parameters-dialog')
            expect(dialog).to_be_visible()
            assert dialog.locator('[data-topaz-parameter]').count() == len(TOPAZ_PARAMETER_FIELDS)
            dialog.get_by_label('降噪', exact=True).fill('0.35')
            dialog.get_by_label('颗粒类型', exact=True).select_option('grey')
            dialog.get_by_label('音频处理', exact=True).select_option('copy')
            expect(dialog.get_by_label('音频码率（千比特／秒）', exact=True)).to_be_disabled()
            dialog.get_by_role('button', name='保存默认参数', exact=True).click()
            expect(dialog).not_to_be_visible()
            assert page.evaluate('window.__saved.topaz_parameters.noise') == 0.35
            page.locator('.topaz-parameters-open').click()
            expect(dialog.get_by_label('降噪', exact=True)).to_have_value('0.35')
            dialog.get_by_label('降噪', exact=True).fill('0.77')
            dialog.get_by_role('button', name='取消', exact=True).click()
            page.locator('.topaz-parameters-open').click()
            expect(dialog.get_by_label('降噪', exact=True)).to_have_value('0.35')
            dialog.get_by_role('button', name='恢复默认', exact=True).click()
            expect(dialog.get_by_label('降噪', exact=True)).to_have_value('0')
            # 恢复默认仍是草稿，取消不影响已保存配置。
            dialog.press('Escape')
            assert page.evaluate('window.__saved.topaz_parameters.noise') == 0.35
            page.locator('.topaz-parameters-open').click()
            page.evaluate('window.__saveError=true')
            dialog.get_by_role('button', name='保存默认参数', exact=True).click()
            expect(dialog.locator('.topaz-parameters-state')).to_contain_text('配置暂时无法写入')
            expect(dialog.get_by_label('降噪', exact=True)).to_be_enabled()
            page.evaluate('window.__saveError=false')
            dialog.get_by_role('button', name='关闭默认超分参数设置', exact=True).click()
            page.screenshot(path=str(output / 'settings-desktop.png'))
            page.locator('.topaz-path').fill('D:/missing')
            page.locator('.upscale-save').click()
            expect(page.locator('.upscale-settings-state')).to_contain_text('请先选择并检测可用')
            assert page.evaluate('window.__saved.topaz_path') == 'D:/Topaz'
            page.locator('.upscale-engine').select_option('realesrgan')
            expect(page.locator('.topaz-parameters-open')).not_to_be_visible()
            page.locator('.upscale-save').click()
            expect(page.locator('.upscale-settings-state')).to_have_text('已保存 · Real-ESRGAN 2×')
            page.locator('.topaz-auto').click()
            expect(page.locator('.topaz-path')).to_have_value('')
            expect(page.locator('.topaz-model')).to_be_enabled()
            page.evaluate('window.__pick=null')
            page.locator('.topaz-pick').click()
            expect(page.locator('.upscale-settings-state')).to_have_text('已取消目录选择')
            expect(page.locator('.topaz-starlight')).to_contain_text('NeuroServer')
            page.locator('.topaz-path').fill('D:/' + '很长的安装路径/' * 20 + 'Topaz Video')
            page.evaluate('''()=>{
                document.querySelector('.topaz-model').selectedOptions[0].textContent='很长的模型名称 · '.repeat(20);
                document.querySelector('.topaz-install-info').textContent='D:\\\\'+'VeryLongModelDirectory'.repeat(30);
                document.querySelector('.upscale-settings-state').textContent='路径检测异常：'+'LongError'.repeat(30);
            }''')
            for width in (1440, 1280, 1024, 800, 640):
                page.set_viewport_size({'width': width, 'height': 900})
                overflow = page.evaluate('''()=>{
                    const pane=document.querySelector('[data-setting-pane="upscale"]');
                    const box=pane.getBoundingClientRect();
                    return [...pane.querySelectorAll('input,select,button,small,.badge')].filter(el=>{
                        if (!el.getClientRects().length) return false;
                        const r=el.getBoundingClientRect();
                        return r.right>Math.min(innerWidth,box.right)+1||r.left<box.left-1||el.scrollWidth>el.clientWidth+1&&el.tagName==='BUTTON';
                    }).map(el=>el.className);
                }''')
                assert overflow == [], (width, overflow)
                page.locator('.upscale-save').scroll_into_view_if_needed()
                expect(page.locator('.upscale-save')).to_be_in_viewport()
                button_box = page.locator('.upscale-save').bounding_box()
                dock_box = page.locator('.dock').bounding_box()
                assert button_box['y'] + button_box['height'] <= dock_box['y'], (width, button_box, dock_box)
                if width == 800:
                    page.screenshot(path=str(output / 'settings-narrow-stress.png'))
            page.locator('.topaz-auto').click()
            expect(page.locator('.upscale-settings-state')).to_have_text('Topaz 已就绪')
            page.screenshot(path=str(output / 'settings-small.png'))
            page.set_viewport_size({'width': 800, 'height': 900})
            page.screenshot(path=str(output / 'settings-narrow.png'))
            assert not errors, errors
            assert 'install_aux_runtime' not in page.evaluate('window.__commands')
            (output / 'ui-results.json').write_text(json.dumps({'page_errors': errors, 'commands': page.evaluate('window.__commands')}, ensure_ascii=False, indent=2), encoding='utf-8')
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_automatic_upscale_switch_and_dlss_layout():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('window.__ready')
            switch = page.get_by_role('switch', name='生成完毕自动超分')
            expect(switch).to_have_attribute('aria-checked', 'false')
            engine = page.locator('.upscale-engine')
            engine.select_option('dlss')
            scale = page.get_by_label('DLSS 放大倍数')
            scale.fill('4')
            switch.click()
            expect(switch).to_have_attribute('aria-checked', 'true')
            assert page.evaluate('window.__saved') is None
            page.locator('.upscale-save').click()
            expect(page.locator('.upscale-settings-state')).to_have_text('已保存 · NVIDIA DLSS 5 4×')
            assert page.evaluate('window.__saved.auto_upscale') is True
            page.reload()
            expect(switch).to_have_attribute('aria-checked', 'true')
            expect(scale).to_have_value('4')

            for width in (1440, 900, 640, 420):
                page.set_viewport_size({'width': width, 'height': 960})
                assert scale.evaluate('''input => {
                    const box = input.getBoundingClientRect();
                    const label = input.previousElementSibling.getBoundingClientRect();
                    const range = input.nextElementSibling.getBoundingClientRect();
                    return label.bottom < box.top && box.bottom < range.top && box.width >= 75 &&
                        Math.max(box.right, label.right, range.right) <= innerWidth;
                }'''), width
                if width in (1440, 420):
                    out = ROOT / 'outputs/topaz-validation'
                    out.mkdir(parents=True, exist_ok=True)
                    page.locator('.dlss-install-info').scroll_into_view_if_needed()
                    page.screenshot(path=str(out / f'auto-upscale-dlss-{width}.png'))

            switch.click()
            page.locator('.upscale-save').click()
            expect(page.locator('.upscale-settings-state')).to_contain_text('已保存')
            page.reload()
            expect(switch).to_have_attribute('aria-checked', 'false')
            expect(scale).to_have_value('4')
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
