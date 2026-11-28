"""真实浏览器选取和拖入 LoRA，通过管理接口保存并检查生成图节点。"""
import socket
import threading
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright

from app import browser_workbench, config
from app.external_models import apply_models
from tests.test_workflow_center import center, import_all, weight


def test_select_drop_and_adjust_lora(center, monkeypatch):
    manager = import_all(center)
    monkeypatch.setattr(config, 'COMFY_DIR', manager.model_root.parent)
    app = FastAPI()
    browser_workbench.install_routes(app, root=manager.root)
    app.mount('/ui', StaticFiles(directory=Path(__file__).resolve().parents[1] / 'web/studio'))

    @app.get('/')
    def page():
        return HTMLResponse("""<section data-setting-pane="workflows"></section>
          <section data-setting-pane="model-composer"></section><section data-setting-pane="model-downloads"></section>
          <script type="module">
          import {bindWorkflowCenter} from '/ui/workflow-center.js';
          window.MinimaxBrowser={};
          const invoke=async (name,args)=>{
            const response=await fetch('/api/workbench/command/'+name,{method:'POST',
              headers:{'Content-Type':'application/json'},body:JSON.stringify(args)});
            const result=await response.json();if(!response.ok)throw Error(result.detail);return result;
          };
          await bindWorkflowCenter(document.body,invoke).load('model-composer');
          </script>""")

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        url = f'http://127.0.0.1:{sock.getsockname()[1]}'
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel='msedge', headless=True)
                tab = browser.new_page()
                tab.goto(url)
                add = tab.get_by_role('button', name='＋ 添加 LoRA / 拖入文件')
                first = weight(manager.root, 'first.safetensors', 'blocks.0.lora_A.weight')
                with tab.expect_file_chooser() as chooser:
                    add.click()
                chooser.value.set_files(first)
                strength = tab.get_by_label('LoRA 1 强度')
                expect(strength).to_have_value('1')
                strength.fill('0.73')
                strength.press('Tab')
                expect(tab.get_by_role('status')).to_contain_text('下次生成生效')
                second = weight(manager.root, 'second.safetensors', 'blocks.0.lora_B.weight')
                add.evaluate("""(button,bytes)=>{
                    const data=new DataTransfer();
                    data.items.add(new File([new Uint8Array(bytes)],'second.safetensors'));
                    button.dispatchEvent(new DragEvent('drop',{dataTransfer:data,bubbles:true}));
                }""", list(second.read_bytes()))
                expect(tab.get_by_label('LoRA 2 强度')).to_have_value('1')
                expect(tab.get_by_role('status')).to_contain_text('下次生成生效')
                expect(tab.locator('dialog')).to_have_count(0)
                tab.reload()
                expect(tab.get_by_label('LoRA 1 强度')).to_have_value('0.73')
                expect(tab.get_by_label('LoRA 2 强度')).to_have_value('1')
                browser.close()
            settings = manager.resolve('preset', '图片')['settings']
            assert [item['strength'] for item in settings['loras']] == [.73, 1]
            assert Path(settings['loras'][0]['path']).read_bytes() == first.read_bytes()
            graph = apply_models({'1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': ''}},
                                  '6': {'class_type': 'KSampler', 'inputs': {}}},
                                 'krea2', manager.root, settings=settings)
            assert [node['inputs']['strength_model'] for node in graph.values()
                    if node['class_type'] == 'LoraLoaderModelOnly'] == [.73, 1]
        finally:
            server.should_exit = True
            thread.join(10)
