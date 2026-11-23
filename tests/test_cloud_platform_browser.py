"""Run the real cloud UI and operator UI against a local cloud API."""
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4
from unittest.mock import patch

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import sync_playwright
from tests.test_cloud_h3_browser import BRIDGE

from cloud_service.app import create_app
from cloud_service.config import Config
from cloud_service.db import CloudJob, User, Wallet
from cloud_service.security import hash_password
from cloud_service.upstream import Upstream


class Handler(SimpleHTTPRequestHandler):
    api_url = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path == "/desktop-workbench/src/index.html":
            html = (ROOT / "desktop-workbench/src/index.html").read_text(encoding="utf-8")
            extension = """<script>
              const originalInvoke = window.__TAURI__.core.invoke;
              window.__TAURI__.core.invoke = async (name, args={}) => {
                if (name === 'platform_service_config') return {base_url: 'API_URL'};
                if (name === 'platform_save_refresh_token') { sessionStorage.setItem('test-refresh',args.token); return; }
                if (name === 'platform_load_refresh_token') return sessionStorage.getItem('test-refresh');
                if (name === 'platform_clear_refresh_token') return sessionStorage.removeItem('test-refresh');
                if (name === 'platform_save_login') { sessionStorage.setItem('test-login',JSON.stringify(args)); return; }
                if (name === 'platform_load_login') return JSON.parse(sessionStorage.getItem('test-login')||'null');
                if (name === 'platform_clear_login') return sessionStorage.removeItem('test-login');
                return originalInvoke(name,args);
              };
            </script>""".replace("API_URL", self.api_url)
            data = html.replace("<head>", "<head>" + BRIDGE + extension, 1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


class UpstreamHandler(BaseHTTPRequestHandler):
    tasks = {}
    calls = []

    def log_message(self, *_args):
        pass

    def send_json(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.calls.append(('GET', self.path, self.headers.get('Authorization')))
        if self.path == '/minimax/v2/query/point_usage_summary':
            return self.send_json({'total_points': 10000, 'available_points': 10000,
                                   'reserved_points': 0, 'mock': True})
        prefix = '/minimax/v2/query/video_generation/'
        if self.path.startswith(prefix):
            task = self.tasks.get(self.path[len(prefix):])
            return self.send_json({'task': task} if task else {'detail': 'not found'}, 200 if task else 404)
        self.send_json({'detail': 'not found'}, 404)

    def do_POST(self):
        self.calls.append(('POST', self.path, self.headers.get('Authorization')))
        if self.path != '/minimax/v2/video_generation':
            return self.send_json({'detail': 'not found'}, 404)
        payload = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
        task_id = str(uuid4())
        self.tasks[task_id] = {'id': task_id, 'status': 'succeeded', 'resolution': '768P',
                               'usage': {'total_seconds': payload['duration']},
                               'content': {'url': 'https://example.com/direct-upstream-video.mp4'}}
        self.send_json({'task_id': task_id})

    def do_DELETE(self):
        self.calls.append(('DELETE', self.path, self.headers.get('Authorization')))
        self.send_json({'ok': True})


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run_worker_once(config, upstream_url):
    code = """import sys
from pathlib import Path
import cloud_service.upstream as source
source.BASE = sys.argv[1]
from cloud_service.db import make_session_factory
from cloud_service.worker import run_once
print(run_once(make_session_factory(sys.argv[2]), Path(sys.argv[3]),
               source.Upstream('local-test-key', 'real', 10000)))
"""
    result = subprocess.run([sys.executable, '-c', code, upstream_url,
                             config.database_url, str(config.object_dir)],
                            cwd=ROOT, capture_output=True, text=True, check=True, timeout=30)
    return result.stdout.strip() == 'True'


def main():
    static = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=static.serve_forever, daemon=True).start()
    UpstreamHandler.tasks, UpstreamHandler.calls = {}, []
    upstream_server = ThreadingHTTPServer(("127.0.0.1", 0), UpstreamHandler)
    threading.Thread(target=upstream_server.serve_forever, daemon=True).start()
    upstream_patch = patch('cloud_service.upstream.BASE',
                           f'http://127.0.0.1:{upstream_server.server_port}/minimax/v2')
    upstream_patch.start()
    api_port = free_port()
    api_url = f"http://127.0.0.1:{api_port}"
    Handler.api_url = api_url
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = Config(f"sqlite:///{(root/'cloud.db').as_posix()}", "secret" * 8, "local-test-key", "mock", 10000,
                        root / "objects", False, (f"http://127.0.0.1:{static.server_port}",), "", "", 587, "", "", "")
        app = create_app(config, Upstream("local-test-key", "real", 10000))
        with app.state.sessions() as session:
            admin_id = str(uuid4())
            session.add(User(id=admin_id, name="rootadmin", email="operator@example.com", password_hash=hash_password("operator-pass-123"), role="admin"))
            session.add(Wallet(user_id=admin_id, available=0, reserved=0))
            session.commit()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=api_port, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(50):
            if server.started:
                break
            time.sleep(.1)
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel="msedge", headless=True)
                context = browser.new_context(viewport={"width": 1365, "height": 900})
                errors = []
                context.add_init_script(f"""
                  window.__TAURI__={{core:{{invoke:async(name,args={{}})=>{{
                    if(name==='platform_service_config')return {{base_url:'{api_url}'}};
                    if(name==='platform_save_refresh_token'){{sessionStorage.setItem('test-refresh',args.token);return}}
                    if(name==='platform_load_refresh_token')return sessionStorage.getItem('test-refresh');
                    if(name==='platform_clear_refresh_token')return sessionStorage.removeItem('test-refresh');
                    if(name==='platform_save_login'){{sessionStorage.setItem('test-login',JSON.stringify(args));return}}
                    if(name==='platform_load_login')return JSON.parse(sessionStorage.getItem('test-login')||'null');
                    if(name==='platform_clear_login')return sessionStorage.removeItem('test-login');
                    if(name==='operator_http'){{const response=await fetch('{api_url}'+args.path,{{method:args.method,headers:args.headers,body:args.body}});return {{status:response.status,body:await response.json()}}}}
                    if(name==='operator_notify'){{window.__notifications=(window.__notifications||0)+1;return}}
                    if(name==='operator_save_session'){{localStorage.setItem('test-operator-session',JSON.stringify({{base_url:args.baseUrl,refresh_token:args.refreshToken}}));return}}
                    if(name==='operator_load_session')return JSON.parse(localStorage.getItem('test-operator-session')||'null');
                    if(name==='operator_clear_session')return localStorage.removeItem('test-operator-session');
                    if(name==='operator_get_close_behavior')return localStorage.getItem('test-operator-close')||'tray';
                    if(name==='operator_set_close_behavior'){{localStorage.setItem('test-operator-close',args.value);return args.value}}
                  }}}}}};
                """)
                client = context.new_page()
                client.on("pageerror", lambda error: errors.append(f"client: {error}"))
                static_url = f"http://127.0.0.1:{static.server_port}"
                client.goto(static_url + "/desktop-workbench/src/cloud-mode/index.html")
                client.get_by_role("button", name="注册账号").click()
                client.locator('input[name="username"]').fill("云端测试")
                client.locator('input[name="email"]').fill("user@example.com")
                client.locator('input[name="password"]').fill("1234")
                client.get_by_role("button", name="创建账号").click()
                client.get_by_role("button", name="忘记密码？").click()
                client.locator('input[name="username"]').fill("云端测试")
                client.locator('input[name="email"]').fill("user@example.com")
                client.get_by_role("button", name="提交找回申请").click()
                client.locator('#resetComplete .subtext').wait_for()
                operator = context.new_page()
                operator.on("pageerror", lambda error: errors.append(f"operator: {error}"))
                operator.goto(static_url + "/cloud-operator/src/index.html")
                assert operator.locator('input[name="server"]').get_attribute('readonly') is not None
                operator.locator('input[name="username"]').fill("rootadmin")
                operator.locator('input[name="password"]').fill("operator-pass-123")
                operator.get_by_role("button", name="登录管理端").click()
                operator.get_by_role("heading", name="营收",exact=True).wait_for()
                operator.reload()
                operator.get_by_role("heading", name="营收",exact=True).wait_for()
                operator.locator('#dock [data-page="settings"]').click()
                operator.locator('#operatorCloseBehavior').select_option('taskbar')
                operator.wait_for_function("localStorage.getItem('test-operator-close')==='taskbar'")
                operator.reload()
                operator.locator('#dock [data-page="settings"]').click()
                assert operator.locator('#operatorCloseBehavior').input_value() == 'taskbar'
                operator.locator('#dock [data-page="resets"]').click()
                operator.get_by_role("heading", name="密码找回").wait_for()
                operator.locator('[data-reset-user]').first.click()
                operator.locator('#resetEvidence').fill('通过独立渠道核验了用户身份与历史订单')
                operator.locator('[data-reset-action="approve"]').click()
                code = operator.locator('input[aria-label="一次性找回验证码"]').input_value()
                assert len(code) == 6 and code.isdigit()
                operator.locator('[data-close]').last.click()
                client.locator('input[name="code"]').fill(code)
                client.locator('input[name="password"]').fill("5678")
                client.locator('#resetComplete button[type="submit"]').click()
                client.locator('input[name="username"]').fill("云端测试")
                client.locator('input[name="password"]').fill("5678")
                client.get_by_role("button", name="登录云端").click()
                client.get_by_role("heading", name="云端概览").wait_for()
                client.locator('[data-action="recharge"]').first.click()
                assert client.locator('.package-grid [data-package-cents]').count() == 7
                client.locator('[data-package-cents="990"]').click()
                assert '500 积分' in client.locator('#rechargeQuote').inner_text()
                assert client.locator('[data-action="show-payment"]').is_visible()
                assert client.locator('.payment-card').count() == 0
                assert client.locator('[data-action="leave-recharge"]').is_visible()
                client.locator('[data-package-cents="1880"]').click()
                assert client.locator('#amount').input_value() == '18.80'
                assert '1,100 积分' in client.locator('#rechargeQuote').inner_text()
                client.locator('[data-amount="10"]').click()
                assert '500 积分' in client.locator('#rechargeQuote').inner_text()
                client.locator('[data-action="show-payment"]').click()
                assert client.locator('.payment-card').count() == 2
                assert client.locator('.payment-card .payment-image').count() == 2
                assert client.locator('.payment-actions [data-action="submit-order"]').is_visible()
                assert client.locator('.payment-actions [data-action="cancel-payment"]').is_visible()
                client.locator('[data-action="cancel-payment"]').click()
                assert client.locator('.payment-card').count() == 0
                assert client.locator('#amount').input_value() == '10'
                client.locator('[data-action="show-payment"]').click()
                client.locator('[data-pay="alipay"]').click()
                assert client.locator('[data-pay="alipay"]').get_attribute('aria-pressed') == 'true'
                client.locator('[data-pay="wechat"]').click()
                assert client.locator('.payment-grid').evaluate('grid => grid.getBoundingClientRect().bottom') <= client.locator('.recharge-screen .notice').evaluate('notice => notice.getBoundingClientRect().top')
                client.locator('[data-action="submit-order"]').click()
                client.get_by_role("dialog").get_by_role("heading", name="充值中心").wait_for()
                assert client.get_by_role("heading", name="云端概览").is_visible()
                client.get_by_text("已预分配 · 待核对",exact=True).wait_for()
                operator.locator('#dock [data-page="pool"]').click()
                operator.get_by_role("heading", name="积分池",exact=True).wait_for()
                assert operator.get_by_text("模拟环境",exact=True).is_visible()
                assert operator.get_by_text("可用积分",exact=True).is_visible()
                operator.screenshot(path=str(ROOT / ".tmp/operator-real.png"), full_page=True)
                operator.locator('#dock [data-page="orders"]').click()
                operator.locator('[data-confirm]').first.click()
                operator.locator("#main").get_by_text("已确认实收",exact=True).wait_for()
                client.locator('.list-modal [data-close]').click()
                client.locator('#dock [data-page="overview"]').click()
                client.wait_for_function("document.querySelector('.balance-card .value')?.textContent.includes('500')")
                client.screenshot(path=str(ROOT / ".tmp/cloud-client-real.png"), full_page=True)
                user_token = httpx.post(api_url + "/auth/login", json={"username": "云端测试", "password": "5678"}).json()["access_token"]
                job = httpx.post(api_url + "/jobs", headers={"Authorization": f"Bearer {user_token}",
                                                          "Idempotency-Key": "browser-review-task"},
                                 json={"payload": {"model": "MiniMax-H3", "content": [{"type": "text", "text": "异常任务界面联调"}],
                                                   "resolution": "480P", "ratio": "16:9", "duration": 4}})
                job.raise_for_status()
                job_id = job.json()["id"]
                with app.state.sessions() as session:
                    record = session.get(CloudJob, job_id)
                    record.status, record.error = "needs_review", "上游提交结果不确定，等待人工核对"
                    session.commit()
                operator.locator('#dock [data-page="review"] .count').get_by_text("1").wait_for()
                operator.locator('#dock [data-page="review"]').click()
                operator.get_by_role("heading", name="异常任务").wait_for()
                operator.locator(f'[data-review="{job_id}"]').click()
                operator.locator('#reviewEvidence').fill("已核对模拟上游任务列表，无对应请求")
                operator.once("dialog", lambda dialog: dialog.accept())
                operator.locator('[data-review-action="release"]').click()
                operator.get_by_text("暂无异常任务").wait_for()
                wallet = httpx.get(api_url + "/wallet", headers={"Authorization": f"Bearer {user_token}"})
                self_wallet = wallet.json()
                assert self_wallet == {"available": 500, "reserved": 0}, self_wallet
                client.locator('[data-action="support"]').click()
                client.locator('#chatText').evaluate("""async el => {
                  const canvas=document.createElement('canvas');canvas.width=8;canvas.height=8;
                  canvas.getContext('2d').fillRect(0,0,8,8);
                  const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
                  const data=new DataTransfer();
                  data.items.add(new File([blob],'error.png',{type:'image/png'}));
                  el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true}));
                }""")
                client.locator('#pastePreview').get_by_text("已粘贴截图", exact=False).wait_for()
                client.locator('#chatText').fill("联调客服消息")
                client.wait_for_timeout(3000)
                assert client.locator('#chatText').input_value()=="联调客服消息"
                assert client.locator('#pastePreview').inner_text()
                client.locator('[data-action="send-chat"]').click()
                client.locator('.chat-body').get_by_text("联调客服消息").wait_for()
                operator.wait_for_function("window.__notifications >= 1")
                operator.locator('#dock [data-page="support"]').click()
                operator.get_by_text("联调客服消息").wait_for()
                operator.locator('img[alt="故障截图"]').wait_for()
                operator.locator('#replyText').fill("已经收到")
                operator.locator('[data-action="reply"]').click()
                operator.get_by_text("已经收到").wait_for()
                client.get_by_text("已经收到").wait_for()
                if "--billing-and-support-only" in sys.argv:
                    assert not errors,errors
                    print("PASS: real desktop cloud UI registration/reset, instant preallocation, one-click confirm, review, support image/message and draft across refresh")
                    browser.close()
                    return
                host = context.new_page()
                host.on("pageerror", lambda error: errors.append(f"host: {error}"))
                host.goto(static_url + "/desktop-workbench/src/index.html")
                host.locator('[data-run-mode="cloud"]').click()
                frame = host.frame_locator('.platform-shell')
                frame.locator('input[name="username"]').fill("云端测试")
                frame.locator('input[name="password"]').fill("5678")
                frame.get_by_role("button", name="登录云端").click()
                frame.get_by_role("heading", name="云端概览").wait_for()
                host.evaluate("window.__recentJobMessage=null; window.addEventListener('message',event=>{if(event.data?.type==='platform-open-task')window.__recentJobMessage=event.data})")
                frame.locator('.recent-job').first.click()
                host.wait_for_function("window.__recentJobMessage?.jobId")
                host.locator('[data-run-mode="cloud"]').click()
                frame.get_by_role("heading", name="云端概览").wait_for()
                host.wait_for_function("document.querySelector('.cloud-points').textContent.includes('500')")
                assert host.locator('.platform-run-switch').is_visible()
                assert host.evaluate("""() => {
                  const header = document.querySelector('#minimax-plan .titlebar').getBoundingClientRect();
                  const frame = document.querySelector('.platform-shell').getBoundingClientRect();
                  return frame.top >= header.bottom - 1 && frame.height <= innerHeight - header.bottom + 1;
                }""")
                assert frame.get_by_role("heading", name="云端概览").bounding_box()["y"] >= host.locator('#minimax-plan .titlebar').bounding_box()["height"]
                assert host.evaluate("""() => {
                  const header = document.querySelector('.titlebar').getBoundingClientRect();
                  const points = document.querySelector('.cloud-points').getBoundingClientRect();
                  const buttons = document.querySelector('.platform-run-options').getBoundingClientRect();
                  return points.right < buttons.left && buttons.top >= header.top && buttons.bottom <= header.bottom;
                }""")
                host.set_viewport_size({"width": 560, "height": 820})
                assert host.evaluate("""() => document.querySelector('.platform-shell').getBoundingClientRect().top >= document.querySelector('#minimax-plan .titlebar').getBoundingClientRect().bottom - 1""")
                assert host.evaluate("""() => {
                  const brand = document.querySelector('.titlebar .brand').getBoundingClientRect();
                  const points = document.querySelector('.cloud-points').getBoundingClientRect();
                  const buttons = document.querySelector('.platform-run-options').getBoundingClientRect();
                  return brand.right <= points.left && points.right < buttons.left;
                }""")
                host.screenshot(path=str(ROOT / ".tmp/cloud-mode-embedded-narrow.png"))
                host.set_viewport_size({"width": 1365, "height": 900})
                assert host.locator('.app .dock').is_hidden()
                frame.locator('#dock [data-page="settings"]').click()
                host.locator('.platform-run-switch').wait_for(state='hidden')
                frame.locator('#dock [data-page="overview"]').click()
                host.locator('.platform-run-switch').wait_for(state='visible')
                frame.get_by_role("button", name="开始视频生成").click()
                host.locator('.platform-shell').wait_for(state='hidden')
                assert host.locator('.app .dock').is_visible()
                assert host.locator('.resolution-select option').count() == 30
                host.locator('.aspect-select').select_option('16:9')
                host.locator('.resolution-size-select').select_option('1080P|16:9')
                host.locator('.duration-input').fill('6')
                host.locator('.duration-input').dispatch_event('input')
                host.locator('.platform-cost-estimate').get_by_text('228', exact=False).wait_for()
                host.evaluate("window.__downloadUrls = []")
                fixture = (ROOT / 'tests/fixtures/mock-upstream-video.mp4').read_bytes()
                host.route('https://example.com/direct-upstream-video.mp4', lambda route: route.fulfill(
                    status=200, body=fixture, content_type='video/mp4',
                    headers={'Access-Control-Allow-Origin': '*'}))
                direct_job = httpx.post(api_url + "/jobs", headers={"Authorization": f"Bearer {user_token}",
                    "Idempotency-Key": "browser-direct-video"}, json={"payload": {"model": "MiniMax-H3",
                    "content": [{"type": "text", "text": "直连下载验证"}], "resolution": "1080P", "ratio": "16:9", "duration": 6}})
                direct_job.raise_for_status()
                upstream_url = f'http://127.0.0.1:{upstream_server.server_port}/minimax/v2'
                assert run_worker_once(config, upstream_url)
                assert run_worker_once(config, upstream_url)
                result = httpx.get(api_url + f"/jobs/{direct_job.json()['id']}",
                    headers={"Authorization": f"Bearer {user_token}"})
                assert result.json()["result_url"] == "https://example.com/direct-upstream-video.mp4"
                assert (result.json()["status"], result.json()["resolution"], result.json()["charged_points"]) == (
                    'succeeded', '768P', 120)
                wallet_after = httpx.get(api_url + '/wallet', headers={"Authorization": f"Bearer {user_token}"})
                assert wallet_after.json() == {'available': 380, 'reserved': 0}
                assert not run_worker_once(config, upstream_url)
                assert httpx.get(api_url + '/wallet', headers={"Authorization": f"Bearer {user_token}"}).json() == wallet_after.json()
                assert not (config.object_dir / "videos").exists()
                assert any(method == 'POST' and path == '/minimax/v2/video_generation' and auth == 'Bearer local-test-key'
                           for method, path, auth in UpstreamHandler.calls)
                assert any(method == 'GET' and path.startswith('/minimax/v2/query/video_generation/')
                           for method, path, _ in UpstreamHandler.calls)
                host.locator('.refresh-tasks').click()
                host.wait_for_function("window.__downloadUrls.includes('https://example.com/direct-upstream-video.mp4')")
                host.wait_for_function(f"window.__downloadBytes === {len(fixture)}")
                pinned_context = browser.new_context(viewport={"width": 1365, "height": 900})
                pinned_script = """window.__transportCalls=[];
                  window.__TAURI__={core:{invoke:async(name,args={})=>{
                    if(name==='platform_service_config')return {base_url:'https://115.231.35.105:8443'};
                    if(name==='platform_load_login')return null;
                    if(name==='platform_load_refresh_token')return sessionStorage.getItem('pinned-refresh');
                    if(name==='platform_save_refresh_token'){sessionStorage.setItem('pinned-refresh',args.token);return}
                    if(name==='platform_save_login'||name==='platform_clear_login'||name==='platform_clear_refresh_token')return;
                    if(name==='operator_notify')return;
                    if(name==='platform_http'||name==='operator_http'){
                      window.__transportCalls.push(args);
                      const response=await fetch('API_URL'+args.path,{method:args.method,body:args.body,headers:args.headers});
                      if(args.responseType==='base64'&&response.ok){
                        const bytes=new Uint8Array(await response.arrayBuffer());
                        let text='';for(const byte of bytes)text+=String.fromCharCode(byte);
                        return {status:response.status,body:{mime:response.headers.get('content-type'),base64:btoa(text)}};
                      }
                      return {status:response.status,body:await response.json()};
                    }
                  }}};""".replace("API_URL", api_url)
                pinned_context.add_init_script(pinned_script)
                pinned = pinned_context.new_page()
                pinned.on("pageerror", lambda error: errors.append(f"pinned: {error}"))
                pinned.goto(static_url + "/desktop-workbench/src/cloud-mode/index.html")
                pinned.get_by_role("button", name="注册账号").click()
                pinned.locator('input[name="username"]').fill("固定证书测试")
                pinned.locator('input[name="email"]').fill("pin@example.com")
                pinned.locator('input[name="password"]').fill("1234")
                pinned.get_by_role("button", name="创建账号").click()
                pinned.get_by_role("button", name="忘记密码？").wait_for()
                pinned.locator('input[name="username"]').fill("固定证书测试")
                pinned.locator('input[name="password"]').fill("1234")
                pinned.get_by_role("button", name="登录云端").click()
                pinned.get_by_role("heading", name="云端概览").wait_for()
                pinned.locator('[data-action="support"]').click()
                pinned.locator('#chatText').evaluate("""async el=>{
                  const c=document.createElement('canvas');c.width=8;c.height=8;c.getContext('2d').fillRect(0,0,8,8);
                  const blob=await new Promise(resolve=>c.toBlob(resolve,'image/png'));
                  const data=new DataTransfer();data.items.add(new File([blob],'pin.png',{type:'image/png'}));
                  el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true}));
                }""")
                pinned.locator('#pastePreview').get_by_text("已粘贴截图", exact=False).wait_for()
                pinned.locator('#chatText').fill("固定证书通道消息")
                pinned.locator('[data-action="send-chat"]').click()
                pinned.wait_for_function("window.__transportCalls.some(x=>x.path.endsWith('/messages-json') && x.body.includes('image_data_url'))")
                pinned_operator = pinned_context.new_page()
                pinned_operator.on("pageerror", lambda error: errors.append(f"pinned_operator: {error}"))
                pinned_operator.goto(static_url + "/cloud-operator/src/index.html")
                pinned_operator.locator('input[name="server"]').fill('https://115.231.35.105:8443')
                pinned_operator.locator('input[name="username"]').fill('rootadmin')
                pinned_operator.locator('input[name="password"]').fill('operator-pass-123')
                pinned_operator.get_by_role("button", name="登录管理端").click()
                pinned_operator.get_by_role("heading", name="营收",exact=True).wait_for()
                pinned_operator.locator('#dock [data-page="support"]').click()
                pinned_operator.get_by_text("固定证书通道消息").wait_for()
                operator.locator('#dock [data-page="settings"]').click()
                operator.locator('[data-action="logout"]').click()
                operator.get_by_role('heading', name='运营与客服登录').wait_for()
                assert operator.evaluate("localStorage.getItem('test-operator-session')") is None
                assert not errors, errors
                print(f"PASS: local API + operator + upstream HTTP simulation; settled 120 points, wallet 380/0; direct video {len(fixture)} bytes; no server video archive")
                pinned_context.close()
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            static.shutdown()
            upstream_server.shutdown()
            upstream_patch.stop()
            app.state.sessions.kw["bind"].dispose()


if __name__ == "__main__":
    main()
