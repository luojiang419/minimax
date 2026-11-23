"""隔离配置和生成服务的实际浏览器交互验收；不改动本机密钥或作品。"""
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from tests.test_cloud_h3_browser import BRIDGE, Handler, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class UXHandler(Handler):
    def do_GET(self):
        if self.path == "/":
            bridge = BRIDGE + """<script>
              const original=window.__TAURI__.core.invoke;
              window.__TAURI__.core.invoke=async(command,args={})=>{
                if(command==='protect_assistant_key')return 'fixture-encrypted';
                if(command==='unprotect_assistant_key')return 'fixture-key';
                if(command==='fetch_assistant_models')return {normalizedBaseUrl:args.request.baseUrl,models:['test-model']};
                if(command==='chat_assistant_api'){
                  window.__chatRequest=args.request;
                  if(window.__chatFail)throw new Error('HTTP 401: invalid key');
                  return '这是测试模型返回的内容';
                }
                return original(command,args);
              };
            </script>"""
            data = (ROOT / "desktop-workbench/src/index.html").read_text(encoding="utf-8").replace("<head>", "<head>" + bridge, 1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def test_workbench_ux():
    server = ThreadingHTTPServer(("127.0.0.1", 0), UXHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    evidence = ROOT / "outputs/workbench-ux-validation"
    evidence.mkdir(parents=True, exist_ok=True)
    results = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width":1440,"height":900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/api/**", lambda route: route.fulfill(json={"items":[],"jobs":[],"total":0,"settings":{},"paused":False}))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator('.dock [data-target="settings"]').click()
            assert page.locator('.performance-preflight').count() == 0
            page.locator('[data-setting="assistant"]').click()
            assert page.locator('.provider-dialog').is_hidden()
            page.locator('.add-provider').click()
            page.locator('.provider-preset').select_option(label='DeepSeek')
            assert page.locator('.provider-base-url').input_value() == 'https://api.deepseek.com'
            assert page.locator('.provider-default-model').input_value() == 'deepseek-chat'
            page.locator('.provider-api-key').fill('fixture-key')
            page.screenshot(path=str(evidence / 'api-add-dialog.png'))
            page.locator('.save-provider').click()
            page.wait_for_function("!document.querySelector('.provider-dialog').open")
            assert page.locator('.provider-choice-card').count() == 1
            saved = page.evaluate("JSON.parse(localStorage.getItem('minimax-assistant-providers'))[0]")
            assert saved['baseUrl'] == 'https://api.deepseek.com/v1'
            assert saved['encryptedKey'] == 'fixture-encrypted' and 'apiKey' not in saved
            page.screenshot(path=str(evidence / 'assistant-cards.png'))
            page.locator('.test-api-chat').click()
            page.locator('.chat-send').click()
            page.wait_for_function("document.querySelector('.chat-state').textContent.includes('测试成功')")
            request = page.evaluate('window.__chatRequest')
            assert request['model'] == 'deepseek-chat' and request['messages'][0]['role'] == 'user'
            page.screenshot(path=str(evidence / 'api-chat.png'))
            page.locator('#assistant-chat-input-editor').fill('第二轮')
            page.locator('.chat-send').click()
            page.wait_for_function("window.__chatRequest.messages.length===3")
            page.wait_for_function("!document.querySelector('.chat-send').disabled")
            page.evaluate('window.__chatFail=true')
            page.locator('#assistant-chat-input-editor').fill('错误测试')
            page.locator('.chat-send').click()
            page.wait_for_function("document.querySelector('.chat-state').textContent==='测试失败'")
            assert 'HTTP 401' in page.locator('.chat-messages').inner_text()
            page.locator('.close-chat').click()
            page.locator('.provider-choice-card').click()
            page.locator('.provider-preset').select_option(label='通义千问 DashScope')
            page.locator('.provider-base-url').fill('https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions/')
            page.locator('.provider-api-key').focus()
            assert page.locator('.provider-base-url').input_value() == 'https://dashscope.aliyuncs.com/compatible-mode/v1'
            page.keyboard.press('Escape')
            page.locator('.dock [data-target="workbench"]').click()
            for width,height in [(1280,820),(1440,900),(1920,1080),(390,844)]:
                page.set_viewport_size({'width':width,'height':height})
                toggle = page.locator('.task-rail-toggle')
                assert toggle.get_attribute('aria-expanded') == 'true'
                toggle.click()
                assert toggle.get_attribute('aria-expanded') == 'false'
                page.wait_for_timeout(400)
                assert page.locator('#videoTaskBody').evaluate('(el)=>el.inert')
                toggle.click()
                page.wait_for_timeout(400)
                page.screenshot(path=str(evidence / f'video-{width}.png'))
                results.append({'video_width':width,'toggle':True})
            page.goto(f'http://127.0.0.1:{server.server_port}/clone-center/')
            page.set_viewport_size({'width':1440,'height':900})
            page.wait_for_selector('#queueToggle')
            assert page.locator('#queueToggle').get_attribute('aria-expanded') == 'true'
            page.locator('#queueToggle').click()
            page.wait_for_timeout(400)
            assert page.locator('#queueBody').evaluate('(el)=>el.inert')
            assert page.locator('#queuePanel').bounding_box()['width'] < 60
            page.screenshot(path=str(evidence / 'clone-collapsed.png'))
            page.locator('#queueToggle').click()
            page.wait_for_timeout(400)
            page.route('**/api/clone/assets', lambda route: route.fulfill(json={'id':'fixture-image'}))
            # 真实 DataTransfer 外部文件拖入，上传仍走正式前端逻辑。
            page.evaluate("""() => {
              const dt=new DataTransfer();dt.items.add(new File([Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmCEAAAAASUVORK5CYII='),c=>c.charCodeAt(0))],'reference.png',{type:'image/png'}));
              const zone=document.querySelector('.reference-assets');
              zone.dispatchEvent(new DragEvent('dragover',{bubbles:true,dataTransfer:dt}));
              zone.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:dt}));
            }""")
            page.wait_for_function("document.querySelectorAll('#materialSlots .material-card').length===1")
            page.wait_for_function("document.querySelector('#materialSlots img').naturalWidth>0")
            assert page.locator('#addMaterials').is_visible()
            page.screenshot(path=str(evidence / 'clone-reference-grid.png'))
            page.evaluate("""() => {
              const dt=new DataTransfer();
              for(let i=0;i<8;i++)dt.items.add(new File(['image'],`extra-${i}.png`,{type:'image/png'}));
              document.querySelector('.reference-assets').dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:dt}));
            }""")
            page.wait_for_function("document.querySelectorAll('#materialSlots .material-card').length===9")
            assert page.locator('#addMaterials').is_hidden()
            page.locator('[data-material-remove]').last.click()
            assert page.locator('#materialSlots .material-card').count() == 8
            assert page.locator('#addMaterials').is_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
    (evidence / 'browser-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
