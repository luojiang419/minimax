"""桌面及 Web 的提示词直通验收；所有生成和助手请求使用隔离桩。"""
import json
import base64
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_cloud_h3_browser import BRIDGE, Handler, sync_playwright

PROMPT = "  一只猴子在吃香蕉\n"
H3 = "integrated_multimodal_description: [Shot 1] A monkey peels a banana, then eats as the camera pushes in.\noverall_soundscape: Rustling.\nnon_diegetic_music: N/A"
PROVIDER = {"id": "test", "name": "测试助手", "baseUrl": "https://example.test/v1", "defaultModel": "test", "enabled": True, "encryptedKey": "fixture-cipher"}
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmCEAAAAASUVORK5CYII=")


class PolicyHandler(Handler):
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/web-policy" or path.startswith("/assets/"):
            source = ROOT / "web" / ("index.html" if path == "/web-policy" else path.removeprefix("/assets/"))
            data = source.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html" if source.suffix == ".html" else "text/css" if source.suffix == ".css" else "text/javascript")
            self.end_headers()
            self.wfile.write(data)
        elif path == "/":
            bridge = BRIDGE.replace("window.__engine = 'local'", "window.__engine = 'compshare_h3'")
            bridge += """<script>
              const originalInvoke = window.__TAURI__.core.invoke;
              window.__TAURI__.core.invoke = async (command,args) => {
                if(command==='unprotect_assistant_key') return 'fixture-key';
                if(command==='optimize_assistant_prompt') {
                  window.__commands.push(command);
                  if(window.__policyFail) throw new Error('测试助手不可用');
                  return {prompt:window.__policyH3,plan:{test:true}};
                }
                return originalInvoke(command,args);
              };
            </script>"""
            data = (ROOT / "desktop-workbench/src/index.html").read_text(encoding="utf-8").replace("<head>", "<head>" + bridge, 1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), PolicyHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    artifacts = ROOT / ".tmp/prompt-policy"
    artifacts.mkdir(parents=True, exist_ok=True)
    results = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            for label, providers in (("无配置", []), ("全部禁用", [{**PROVIDER, "enabled": False}]), ("配置不完整", [{**PROVIDER, "baseUrl": " "}]), ("缺少密钥", [{**PROVIDER, "encryptedKey": ""}]), ("已配置", [PROVIDER]), ("助手失败", [PROVIDER])):
                page = browser.new_page(viewport={"width": 1280, "height": 820})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.add_init_script("localStorage.setItem('minimax-assistant-providers', " + json.dumps(json.dumps(providers)) + ");")
                page.add_init_script("window.__policyH3=" + json.dumps(H3) + ";window.__policyFail=" + json.dumps(label == "助手失败") + ";")
                page.route("**/api/**", lambda route: route.fulfill(json={"jobs": [], "items": [], "total": 0}))
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.wait_for_function("window.__TAURI__ && document.querySelector('.resolution-select').value.includes('|')")
                page.evaluate("""() => {
                  // 旧草稿的错误优化结果不能被新策略沿用。
                  document.querySelector('.compiled-prompt').value = 'For the target video, <Picture 1>';
                }""")
                page.locator('.dock [data-target="workbench"]').click()
                page.locator('.reference-editor').fill(PROMPT)
                page.locator('.duration-input').fill('5')
                page.locator('.generate').click()
                page.wait_for_function("window.__submitted && !document.querySelector('.generate').disabled")
                commands = page.evaluate("window.__commands")
                assert "optimize_local_qwen_prompt" not in commands
                submitted = page.evaluate("window.__submitted")
                if label == "助手失败":
                    assert submitted["content"][0]["text"] == PROMPT.strip()
                    assert "测试助手不可用" in page.locator('.workbench-subtitle').inner_text()
                    assert page.evaluate("JSON.parse(localStorage.getItem('minimax-cloud-h3-tasks'))[0].promptPlan") == {}
                else:
                    assert submitted, label + ": " + page.locator('.preview-message').inner_text()
                    expected = H3 if label == "已配置" else PROMPT.strip()
                    assert submitted["content"][0]["text"] == expected
                    assert page.locator('.compiled-prompt').input_value() == (H3 if label == "已配置" else PROMPT)
                    if label != "已配置":
                        assert "optimize_assistant_prompt" not in commands
                        assert page.evaluate("JSON.parse(localStorage.getItem('minimax-cloud-h3-tasks'))[0].promptPlan") == {}
                        assert len(submitted["content"]) == 1
                if label == "无配置":
                    page.screenshot(path=str(artifacts / "desktop-direct.png"))
                    # 用真实 File/拖放事件检验首尾帧、多参考仍上传素材，不触发助手。
                    for mode, roles in (("keyframes", ["first_frame", "last_frame"]), ("references", [None])):
                        page.locator(f'[data-work-mode="{mode}"]').click()
                        for role in roles:
                            page.evaluate("""({bytes,role}) => {
                              const data = new DataTransfer();
                              data.items.add(new File([new Uint8Array(bytes)],'test.png',{type:'image/png'}));
                              const target = role ? document.querySelector(`[data-frame-role="${role}"]`) : document.querySelector('.asset-grid');
                              target.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:data}));
                            }""", {"bytes": list(PNG), "role": role})
                        page.evaluate("window.__submitted=null")
                        page.locator('.generate').click()
                        page.wait_for_function("window.__submitted && !document.querySelector('.generate').disabled")
                        payload = page.evaluate("window.__submitted")
                        assert payload, page.locator('.preview-message').inner_text()
                        assert len(payload["content"]) == len(roles) + 1
                        assert payload["content"][0]["text"] == PROMPT.strip()
                        assert "optimize_assistant_prompt" not in page.evaluate("window.__commands")
                    results.append("桌面：首尾帧、多参考原文及素材直通")
                assert not errors, errors
                results.append("桌面：" + label)
                page.close()

            # Web 在同一页面上切换配置，不能复用直通前后的错误缓存。
            page = browser.new_page(viewport={"width": 1280, "height": 820})
            state = {"enabled": False, "submissions": [], "optimizations": 0}

            def web_api(route):
                path = urlparse(route.request.url).path
                if path == "/api/config":
                    data = {"resolutions": ["0.2MP 16:9 - 608x352"], "defaults": {"resolution": "0.2MP 16:9 - 608x352", "duration": 3, "steps": 12}}
                elif path == "/api/prompt-optimizer/status":
                    data = {"enabled": state["enabled"]}
                elif path == "/api/optimize-prompt":
                    state["optimizations"] += 1
                    data = {"prompt": H3, "plan": {"test": True}, "optimizer": {"source": "assistant", "name": "测试助手"}}
                elif path == "/api/generate-upload":
                    state["submissions"].append(route.request.post_data_buffer)
                    data = {"id": "test-job"}
                elif path == "/api/preflight":
                    data = {"ok": True, "summary": "隔离预检通过"}
                elif path == "/api/status":
                    data = {"ready": True, "h3_nodes": {"ok": True}}
                elif path in ("/api/works", "/api/jobs"):
                    data = []
                else:
                    data = {"status": "queued", "items": [], "total": 0}
                route.fulfill(json=data)

            page.route("**/api/**", web_api)
            page.goto(f"http://127.0.0.1:{server.server_port}/web-policy")
            page.wait_for_function("document.querySelector('#resolution').options.length > 0")
            page.locator('#prompt-editor').fill(PROMPT)
            for enabled in (False, True, False):
                state["enabled"] = enabled
                count = len(state["submissions"])
                page.locator('#generate').click()
                page.wait_for_function("!document.querySelector('#generate').disabled")
                assert len(state["submissions"]) == count + 1, page.locator('#jobText').inner_text()
                assert (H3 if enabled else PROMPT).encode() in state["submissions"][-1].replace(b"\r\n", b"\n")
                assert page.locator('#compiledPrompt').input_value() == (H3 if enabled else PROMPT)
            assert state["optimizations"] == 1
            page.screenshot(path=str(artifacts / "web-direct.png"))
            results.append("Web：无配置→启用助手→禁用助手，无旧优化结果残留")
            browser.close()
        print(json.dumps(results, ensure_ascii=False))
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
