"""桌面必须先发现实际端口，再读取配置、提交及连接克隆页面。"""
import json
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse

from tests.test_cloud_h3_browser import BRIDGE, ROOT, Handler, sync_playwright


def test_desktop_uses_discovered_port_for_all_local_requests():
    address = "http://127.0.0.1:47231"

    class DynamicHandler(Handler):
        def do_GET(self):
            if self.path == "/":
                bridge = BRIDGE + """<script>
                const originalInvoke=window.__TAURI__.core.invoke;
                window.__TAURI__.core.invoke=async(command,args={}) => {
                  if(['service_status','service_endpoint'].includes(command)) return {running:true,web_url:ADDRESS,message:'临时端口服务'};
                  if(command==='get_assistant_settings') return {enabled:false};
                  return originalInvoke(command,args);
                };</script>""".replace("ADDRESS", json.dumps(address))
                data = (ROOT / "desktop-workbench/src/index.html").read_text(encoding="utf-8").replace("<head>", "<head>" + bridge, 1).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(data)
            else:
                super().do_GET()

    server = ThreadingHTTPServer(("127.0.0.1", 0), DynamicHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    requests, submissions, errors = [], [], []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 820})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (errors.append(dialog.message), dialog.dismiss()))

            def api(route):
                requests.append(route.request.url)
                assert route.request.url.startswith(address + "/"), route.request.url
                path = urlparse(route.request.url).path
                if path == "/api/config":
                    data = {"resolutions": ["0.2MP 16:9 - 608x352"], "defaults": {"resolution": "0.2MP 16:9 - 608x352", "duration": 2, "steps": 8}, "acceleration_mode": "standard"}
                elif path == "/api/node-info":
                    data = {"api": "minimax-compute-node", "version": 1}
                elif path == "/api/status":
                    data = {"ready": True, "h3_nodes": {"ok": True}, "queue": {}, "works_count": 0}
                elif path == "/api/preflight":
                    data = {"summary": "资源正常"}
                elif path == "/api/generate-upload":
                    submissions.append(route.request.post_data_buffer)
                    data = {"id": "dynamic-port-job", "status": "queued"}
                else:
                    data = {"jobs": [], "items": [], "total": 0}
                route.fulfill(json=data)

            page.route("**/api/**", api)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.wait_for_function("document.querySelector('.settings-service-address').textContent.includes('47231')")
            page.wait_for_function("document.querySelector('.resolution-select').options.length === 1")
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('[data-work-mode="keyframes"]').click()
            page.locator('#creation-prompt-editor').fill("一只猫走向窗边")
            with page.expect_response('**/api/generate-upload'):
                page.locator('.generate').click()
            assert submissions and "一只猫走向窗边".encode() in submissions[0]
            assert any(url.endswith("/api/config") for url in requests)
            # 使用安装版功能页资源，并在首次 API 请求前传递发现的地址。
            page.locator('.dock [data-target="clone"]').click()
            page.wait_for_function("new URL(document.querySelector('.clone-center-frame').src).searchParams.get('apiBase') === 'http://127.0.0.1:47231'")
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
