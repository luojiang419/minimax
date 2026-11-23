"""正式模型管理网格使用真实识别/保存后端；原生选择器以测试路径替代。"""
import json
import re
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.external_models import command
from tests.test_external_models import assets, weight

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright

BRIDGE = '''<script type="module">
import {bindExternalModelSettings} from '/external-model-settings.js';
const root=document.querySelector('#minimax-plan');
root.querySelectorAll('.page').forEach(p=>p.classList.toggle('active',p.dataset.page==='settings'));
root.querySelectorAll('[data-setting-pane]').forEach(p=>p.classList.toggle('active',p.dataset.settingPane==='external-models'));
root.querySelectorAll('[data-setting]').forEach(p=>p.classList.toggle('active',p.dataset.setting==='external-models'));
const invoke=async(command,args={})=>{
 const r=await fetch('/__external/'+command,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)});
 const data=await r.json();if(!r.ok)throw Error(data.detail);return data;
};
await bindExternalModelSettings(root,invoke).load();window.__ready=true;
</script>'''


def test_external_model_grid_scan_candidates_save_lora_and_not_found(tmp_path):
    library = tmp_path / 'existing library'
    assets(library / 'models')
    lora = weight(library / 'loras/Art.safetensors', {'transformer.lora_A.weight': [1]})

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT / 'desktop-workbench/src'), **kwargs)

        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path != '/':
                return super().do_GET()
            html = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
            html = re.sub(r'<script type="module" src="\./(?:demo-runtime|updater-ui)\.js[^>]*></script>', '', html)
            self.send_response(200)
            self.send_header('Content-Type', 'text/html;charset=utf-8')
            self.end_headers()
            self.wfile.write(html.replace('</body>', BRIDGE + '</body>').encode())

        def do_POST(self):
            name = self.path.removeprefix('/__external/')
            args = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            try:
                value = str(library) if name == 'pick_external_model_path' else command(name, args, tmp_path)
                code = 200
            except (ValueError, OSError) as error:
                value, code = {'detail': str(error)}, 400
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(value).encode())

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    output = ROOT / 'outputs/external-model-validation'
    output.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 1050})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('window.__ready')
            expect(page.locator('.external-model-rows tr')).to_have_count(3)
            page.get_by_role('button', name='选择模型目录', exact=True).click()
            expect(page.locator('.external-library-status')).to_contain_text('已识别 Krea2')
            expect(page.get_by_label('Krea2 主模型', exact=True)).to_have_value(re.compile('krea2_turbo'))
            page.get_by_label('模型库目录', exact=True).fill(str(library / 'missing'))
            expect(page.locator('.external-library-status')).to_contain_text('存在的模型目录')
            page.get_by_label('模型库目录', exact=True).fill(str(library))
            expect(page.locator('.external-library-status')).to_contain_text('已识别 Krea2')
            krea = page.locator('[data-model-family="krea2"]')
            krea.get_by_role('button', name='目录', exact=True).first.click()
            expect(krea.locator('.external-model-status')).to_have_text('模型组件已就绪')
            expect(krea.locator('.external-components select').first).to_have_value(re.compile('krea2_turbo'))
            krea.get_by_role('button', name='＋ 添加 LoRA', exact=True).click()
            krea.get_by_label('Krea2 LoRA', exact=True).select_option(str(lora))
            krea.get_by_label('Krea2 LoRA 强度', exact=True).fill('0.65')
            krea.get_by_role('button', name='保存', exact=True).click()
            expect(krea.locator('.external-model-status')).to_contain_text('已保存')
            saved = json.loads((tmp_path / 'config/external-models.json').read_text(encoding='utf-8'))['models']['krea2']
            assert saved['loras'] == [{'path': str(lora), 'strength': .65}]
            for width in [1440, 1024, 640]:
                page.set_viewport_size({'width': width, 'height': 1050})
                assert page.locator('[data-setting-pane="external-models"]').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
                page.screenshot(path=str(output / f'models-{width}.png'))
            krea.get_by_label('Krea2 模型地址', exact=True).fill(str(library / 'missing'))
            krea.get_by_role('button', name='识别', exact=True).first.click()
            expect(krea.locator('.external-model-status')).to_have_text('未发现模型')
            # 新目录中出现多个候选后，不能静默改用任意一个。
            weight(library / 'models/diffusion_models/krea2_turbo_bf16.safetensors')
            krea.get_by_label('Krea2 模型地址', exact=True).fill(str(library))
            krea.get_by_role('button', name='识别', exact=True).first.click()
            expect(krea.locator('.external-model-status')).to_contain_text('多个候选')
            krea.get_by_label('Krea2 主模型', exact=True).select_option(saved['components']['model'])
            krea.get_by_role('button', name='保存', exact=True).click()
            expect(krea.locator('.external-model-status')).to_contain_text('已保存')
            page.reload();page.wait_for_function('window.__ready')
            expect(page.get_by_label('Krea2 LoRA 强度', exact=True)).to_have_value('0.65')
            # 外部拖入单个组件，不改其他组件；多目录候选保存和刷新后仍可切换。
            alternate = assets(tmp_path / 'another-model-library')
            dt = page.evaluate_handle("""path=>{const data=new DataTransfer();data.setData('text/uri-list',path);return data;}""", alternate['clip'].as_uri())
            krea.get_by_label('Krea2 文本编码器',exact=True).locator('..').dispatch_event('drop',{'dataTransfer':dt})
            expect(krea.get_by_label('Krea2 文本编码器',exact=True)).to_have_value(str(alternate['clip']))
            expect(krea.get_by_label('Krea2 主模型',exact=True)).to_have_value(saved['components']['model'])
            dt = page.evaluate_handle("""path=>{const data=new DataTransfer();data.setData('text/plain',path);return data;}""",str(alternate['model']))
            krea.locator('.external-model-drop').first.dispatch_event('drop',{'dataTransfer':dt})
            expect(krea.get_by_label('Krea2 主模型',exact=True).locator('option')).to_have_count(4)
            krea.get_by_label('Krea2 主模型',exact=True).select_option(str(alternate['model']))
            # 普通浏览器没有 File.path，按已登记模型库的文件头指纹定位原 LoRA。
            dt = page.evaluate_handle("""args=>{const data=new DataTransfer();data.items.add(new File([new Uint8Array(args.bytes)],args.name));return data;}""",{'bytes':list(lora.read_bytes()),'name':lora.name})
            krea.locator('.external-loras').dispatch_event('drop',{'dataTransfer':dt})
            expect(krea.locator('.external-model-status')).to_contain_text('已引用并识别')
            payload=page.evaluate('''async args=>{
              const {externalDropPayload}=await import('/external-model-settings.js');
              const file=new File([new Uint8Array(args.bytes)],args.name);
              const child={isFile:true,file:resolve=>resolve(file)};let calls=0;
              const folder={isDirectory:true,createReader:()=>({readEntries:resolve=>resolve(++calls===1?[child]:[])})};
              return externalDropPayload({getData:()=>'',items:[{kind:'file',webkitGetAsEntry:()=>folder}]});
            }''',{'bytes':list(lora.read_bytes()),'name':lora.name})
            assert payload['files'][0]['name']==lora.name and len(payload['files'][0]['header_sha256'])==64
            multi=page.evaluate('''async args=>{
              const {externalDropPayload}=await import('/external-model-settings.js');
              const file=new File([new Uint8Array(args.bytes)],args.name);let protectedMode=false;
              const first={isFile:true,file:resolve=>queueMicrotask(()=>{protectedMode=true;resolve(file);})};
              const second={isFile:true,file:resolve=>resolve(file)};
              return externalDropPayload({getData:()=>'',items:[{kind:'file',webkitGetAsEntry:()=>first},
                {kind:'file',webkitGetAsEntry:()=>{if(protectedMode)throw Error('drop data protected');return second;}}]});
            }''',{'bytes':list(lora.read_bytes()),'name':lora.name})
            assert len(multi['files'])==2

            expect(krea.get_by_label('Krea2 LoRA',exact=True)).to_have_count(1)
            krea.get_by_role('button',name='保存',exact=True).click()
            expect(krea.locator('.external-model-status')).to_contain_text('已保存')
            page.reload();page.wait_for_function('window.__ready')
            expect(krea.get_by_label('Krea2 主模型',exact=True)).to_have_value(str(alternate['model']))
            expect(krea.get_by_label('Krea2 文本编码器',exact=True)).to_have_value(str(alternate['clip']))
            page.screenshot(path=str(output/'model-drop-reference.png'))
            # 全局恢复同时清理已保存配置和未保存的目录、组件、LoRA。
            page.evaluate("localStorage.setItem('minimax-image-studio-draft-v1',JSON.stringify({imageModel:'krea2',prompt:'保留草稿',steps:8}))")
            page.get_by_label('模型库目录',exact=True).fill(str(library))
            expect(page.locator('.external-library-status')).to_contain_text('已识别')
            reset=page.get_by_role('button',name='恢复默认使用',exact=True)
            # 写入失败必须保留界面并恢复按钮，不能显示重置成功。
            page.route('**/__external/reset_external_models',lambda route:route.fulfill(status=500,json={'detail':'测试写入失败'}))
            reset.click()
            expect(page.locator('.external-library-status')).to_have_text('测试写入失败')
            expect(reset).to_be_enabled()
            assert json.loads((tmp_path/'config/external-models.json').read_text(encoding='utf-8'))['models']['krea2']['components']
            page.unroute('**/__external/reset_external_models')
            pending_saves=[]
            page.route('**/__external/save_external_models',lambda route:pending_saves.append(route))
            with page.expect_request('**/__external/save_external_models'):
                krea.get_by_role('button',name='保存',exact=True).click()
            reset.click()
            expect(reset).to_be_disabled()
            expect(page.locator('.external-library-status')).to_have_text('正在恢复默认模型…')
            assert pending_saves
            pending_saves[0].continue_()
            expect(page.locator('.external-library-status')).to_contain_text('已清空所有外部模型及 LoRA 配置')
            from app.external_models import defaults, load_settings
            assert load_settings(tmp_path)==defaults()
            expect(page.get_by_label('模型库目录',exact=True)).to_have_value('')
            for family in ['qwen21','krea2','h3']:
                row=page.locator(f'[data-model-family="{family}"]')
                expect(row.locator('input[type="text"]').first).to_have_value('')
                expect(row.locator('.external-lora-item')).to_have_count(0)
                assert row.locator('.external-components select').evaluate_all('(nodes)=>nodes.every(n=>n.value===""&&n.options.length===(n.getAttribute("aria-label").startsWith("H3 ")?2:1))')
            expect(page.locator('[data-model-family="qwen21"] .external-model-status')).to_have_text('使用工作台默认模型')
            expect(page.locator('[data-model-family="h3"] .external-model-status')).to_have_text('使用工作台默认模型')
            assert page.evaluate("JSON.parse(localStorage.getItem('minimax-image-studio-draft-v1'))")=={'imageModel':'qwen-image-2.1','prompt':'保留草稿','steps':20}
            page.set_viewport_size({'width':1440,'height':1050})
            page.screenshot(path=str(output/'models-reset-default.png'))
            page.reload()
            page.wait_for_function('window.__ready')
            expect(krea.get_by_label('Krea2 主模型',exact=True)).to_have_value('')
            # 重置前发出的目录识别晚到时，不得把旧组件重新填回页面。
            held=[]
            page.route('**/__external/scan_external_model_directory',lambda route:held.append(route))
            page.get_by_label('模型库目录',exact=True).fill(str(library))
            page.get_by_role('button',name='重新识别目录',exact=True).click()
            expect(page.locator('.external-library-status')).to_contain_text('正在递归识别')
            reset.click()
            expect(page.locator('.external-library-status')).to_contain_text('已清空所有外部模型及 LoRA 配置')
            assert held
            for route in held:
                route.fulfill(json=command('scan_external_model_directory',{'path':str(library)},tmp_path))
            page.wait_for_load_state('networkidle')
            expect(krea.get_by_label('Krea2 主模型',exact=True)).to_have_value('')
            expect(page.locator('.external-library-status')).to_contain_text('已清空所有外部模型及 LoRA 配置')
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
