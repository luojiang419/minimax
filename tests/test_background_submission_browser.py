"""正式页面慢助手排队与 IndexedDB 恢复验收，隔离所有生成请求。"""

import json
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest

pytest_plugins = ('tests.test_image_studio_viewer_browser',)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from tests.test_prompt_policy_browser import PolicyHandler, PROVIDER, H3  # noqa: E402
from tests.test_cloud_h3_browser import BRIDGE  # noqa: E402


def wait_routes(current, routes, count):
    deadline = time.monotonic() + 3
    while len(routes) < count and time.monotonic() < deadline:
        current.wait_for_timeout(10)
    assert len(routes) == count


class Handler(PolicyHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            bridge = BRIDGE.replace("window.__engine = 'local'", "window.__engine = 'compshare_h3'")
            bridge += """<script>
              const original = window.__TAURI__.core.invoke;
              window.__compiles = []; window.__payloads = [];
              window.__TAURI__.core.invoke = async (command,args) => {
                if (command === 'unprotect_assistant_key') return 'fixture-key';
                if (command === 'optimize_assistant_prompt') {
                  window.__compiles.push(args.request);
                  return new Promise(resolve => { window.__finishCompile = () => resolve({prompt:window.__policyH3,plan:{brief:args.request.prompt}}); });
                }
                if (command === 'cloud_h3_submit') {
                  window.__payloads.push(args.payload);
                  return {task_id:'cloud-' + window.__payloads.length};
                }
                return original(command,args);
              };
            </script>"""
            html = (ROOT / "desktop-workbench/src/index.html").read_text(encoding="utf-8").replace('<head>', '<head>' + bridge, 1)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode())
        elif path in {"/demo-runtime.js", "/clone-center/app.js"}:
            script = (ROOT / "desktop-workbench/src" / path.lstrip('/')).read_text(encoding="utf-8")
            script += "\nwindow.__queue=submissionQueue; window.__runtime=runtime;\n" if path == '/demo-runtime.js' else "\nwindow.__cloneState=state; window.__cloneUpdate=update;\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.end_headers()
            self.wfile.write(script.encode())
        elif path == "/queue-fixture":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<!doctype html><body>Queue fixture</body>")
        elif path == '/image-page':
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            source=(ROOT / 'web/image-studio/index.html').read_text(encoding='utf-8')
            self.wfile.write(source.replace('<head>','<head><base href="/image-studio/">',1).encode())
        else:
            super().do_GET()


@pytest.fixture
def page():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            current = browser.new_page(viewport={"width": 1280, "height": 820})
            errors = []
            current.on("pageerror", lambda error: errors.append(str(error)))
            yield current, f"http://127.0.0.1:{server.server_port}", errors
            browser.close()
    finally:
        server.shutdown()


def test_desktop_slow_assistant_allows_two_independent_submissions(page):
    current, base, errors = page
    current.add_init_script("localStorage.setItem('minimax-assistant-providers', " + json.dumps(json.dumps([PROVIDER])) + ");")
    current.route("**/api/**", lambda route: route.fulfill(json={"jobs": [], "items": [], "total": 0}))
    current.goto(base)
    current.wait_for_function("window.__queue && document.querySelector('.resolution-select').value.includes('|')")
    current.evaluate("window.__policyH3=" + json.dumps(H3))
    current.locator('.dock [data-target="workbench"]').click()
    current.locator('.reference-editor').fill('第一项创作')
    current.locator('.duration-input').fill('5')
    current.locator('.generate').click()
    current.wait_for_function("window.__compiles.length === 1 && !document.querySelector('.generate').disabled")
    assert current.locator('.preview-title').inner_text() == '准备提示词'
    assert current.locator('[data-pipeline-step="-1"]').get_attribute('aria-current') == 'step'
    output = ROOT / 'outputs/background-queue-validation'
    output.mkdir(parents=True, exist_ok=True)
    current.screenshot(path=str(output / 'desktop-preparing.png'))
    current.locator('.reference-editor').fill('第二项创作')
    current.locator('.duration-input').fill('7')
    current.locator('.aspect-select').select_option('3:4')
    current.locator('.resolution-size-select').select_option('2K|3:4')
    current.locator('.generate').click()
    current.wait_for_function("window.__queue.rows().length === 2 && !document.querySelector('.generate').disabled")
    assert current.evaluate('window.__compiles.length') == 1
    assert current.locator('.task-card').count() == 2
    current.locator('.reference-editor').fill('第三项尚未提交的草稿')
    current.evaluate('window.__finishCompile()')
    current.wait_for_function('window.__compiles.length === 2')
    current.evaluate('window.__finishCompile()')
    current.wait_for_function('window.__payloads.length === 2 && window.__queue.rows().length === 0')
    assert [row['prompt'] for row in current.evaluate('window.__compiles')] == ['第一项创作', '第二项创作']
    payloads = current.evaluate('window.__payloads')
    assert [row['duration'] for row in payloads] == [5, 7]
    assert (payloads[1]['resolution'], payloads[1]['ratio']) == ('2K', '3:4')
    assert current.locator('.work-prompt').input_value() == '第三项尚未提交的草稿'
    assert not current.locator('.compiled-prompt').input_value()
    current.screenshot(path=str(output / 'desktop-queue.png'))
    assert not errors, errors


def test_queue_cancel_failure_and_file_snapshot_survive_reload(page):
    current, base, errors = page
    current.goto(base + '/queue-fixture')
    current.evaluate("""async () => {
      const {SubmissionQueue} = await import('/submission-queue.js');
      window.events = []; window.completed = [];
      window.q = new SubmissionQueue('recovery-test', async (draft, context) => {
        window.events.push(draft.text);
        if(draft.text === 'first') await new Promise(resolve => {window.releaseFirst = resolve;});
        context.check();
        if(draft.text === 'fail') throw new Error('助手不可用');
        await context.submitting(); window.completed.push(draft.text);
        return {id:'generated-' + draft.text};
      });
      await q.start();
      const data = {text:'first',file:new File(['original'], 'reference.txt')};
      window.first = (await q.add(data)).id;
      data.text = 'mutated';
      window.second = (await q.add({text:'cancel-before-start'})).id;
      await q.add({text:'fail'});
      await q.add({text:'last'});
      await q.cancel(second); await q.cancel(first);
      window.releaseFirst();
    }""")
    current.wait_for_function("window.completed.includes('last')")
    assert current.evaluate('window.events') == ['first', 'fail', 'last']
    assert current.evaluate('window.completed') == ['last']
    assert current.evaluate('window.q.rows().find(row=>row.status==="error").error') == '助手不可用'
    # 保留仅准备中的 File 快照和处于提交边界的快照，模拟窗口关闭。
    current.evaluate("""async () => {
      window.pause = new Promise(() => {});
      q.run = async () => { await window.pause; };
      const preparing = await q.add({text:'recover',file:new File(['original'], 'reference.txt')});
      const uncertain = await q.add({text:'uncertain'});
      Object.assign(uncertain,{status:'running',phase:'submitting'}); await q.write(uncertain);
    }""")
    current.reload()
    current.evaluate("""async () => {
      const {SubmissionQueue} = await import('/submission-queue.js');
      window.recovered = [];
      window.q = new SubmissionQueue('recovery-test', async (draft, context) => {
        recovered.push({text:draft.text,file:await draft.file.text(),name:draft.file.name});
        await context.submitting(); return {id:'restored'};
      });
      await q.start();
    }""")
    current.wait_for_function('window.recovered.length === 1 && !window.q.busy')
    assert current.evaluate('window.recovered') == [{'text': 'recover', 'file': 'original', 'name': 'reference.txt'}]
    assert current.evaluate('window.q.rows().filter(row=>row.status==="error").length') == 2
    assert not errors, errors


def test_web_video_background_preparation_uses_original_snapshot(studio):
    from tests.test_shared_browser_workbench import install
    current, base, data, errors, dialogs = install(studio)
    data['providers'] = [{'id':'server-managed','name':'服务器助手','baseUrl':base,
                          'defaultModel':'server','models':['server'],'serverManaged':True,'enabled':True}]
    optimizations, submissions = [], []
    current.route('**/api/workbench/command/optimize_server_prompt', lambda route: optimizations.append(route))

    def submit(route):
        submissions.append(route.request.post_data_buffer)
        job={'id':'generated-'+str(len(submissions)),'status':'queued','message':'等待生成资源','created_at':time.time()}
        data['jobs'].append(job)
        route.fulfill(json=job)

    current.route('**/api/generate-upload', submit)
    current.reload()
    current.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    current.locator('.dock [data-target="workbench"]').click()
    current.locator('.reference-editor').fill('第一条需求')
    current.locator('.generate').click()
    wait_routes(current, optimizations, 1)
    expect(current.locator('.preview-title')).to_have_text('准备提示词')
    current.locator('.reference-editor').fill('第二条需求')
    current.locator('.generate').click()
    expect(current.locator('.task-card')).to_have_count(2)
    assert len(optimizations) == 1
    optimizations[0].fulfill(json={'prompt': H3, 'optimizer': {'source': 'assistant'}})
    wait_routes(current, optimizations, 2)
    optimizations[1].fulfill(json={'prompt': H3, 'optimizer': {'source': 'assistant'}})
    current.wait_for_function('document.querySelector(".task-card[data-job-id=generated-2]") && !document.querySelector(".task-card[data-job-id^=prepare-]")')
    assert len(submissions) == 2
    assert '第一条需求'.encode() in submissions[0]
    assert '第二条需求'.encode() in submissions[1]
    assert current.locator('.work-prompt').input_value() == '第二条需求'
    assert not errors, errors
    assert not dialogs, dialogs


def test_cloud_clone_prepares_in_parent_queue_without_blocking_editor(page):
    current, base, errors = page
    pending_compiles = []

    def api(route):
        path = urlparse(route.request.url).path
        if path.endswith('/compile-prompt'):
            pending_compiles.append(route)
        elif path.endswith('/clip'):
            route.fulfill(body=b'video', content_type='video/mp4')
        else:
            route.fulfill(json={'items': [], 'total': 0, 'paused': False,
                'resolutions': ['0.2MP 4:3 - 512x384'], 'settings': {'upscale': False, 'steps': 12}, 'models': {}})

    current.route('**/api/**', api)
    current.goto(base)
    current.wait_for_function('window.__queue')
    current.evaluate('window.__serviceRunning=true')
    current.locator('.dock [data-target="clone"]').click()
    current.wait_for_function('document.querySelector(".clone-center-frame")?.contentWindow.__cloneState?.materialWorkflow')
    frame = current.frame_locator('.clone-center-frame')
    frame.locator('#supplement').evaluate("""element => {
      Object.assign(window.__cloneState,{sourceId:'source',url:'source.mp4',name:'source.mp4',duration:6,start:0,end:6});
      window.__cloneUpdate();
    }""")
    frame.locator('#supplement-editor').fill('第一项克隆 <Video 1>')
    frame.locator('#generate').click()
    current.wait_for_function('window.__queue.rows().length === 1')
    frame.locator('#generate').wait_for(state='visible')
    assert frame.locator('#generate').is_enabled()
    current.wait_for_function('document.querySelector(".clone-center-frame").contentDocument.querySelector("#progressTitle")?.textContent.includes("准备提示词")')
    frame.locator('#supplement-editor').fill('第二项克隆 <Video 1>')
    frame.locator('#generate').click()
    current.wait_for_function('window.__queue.rows().length === 2')
    assert frame.locator('#generate').is_enabled()
    assert len(pending_compiles) == 1
    frame.locator('#queue .job').last.click()
    assert frame.locator('#progressTitle').inner_text() == '准备提示词'
    assert frame.locator('[data-pipeline-step="-1"]').get_attribute('aria-current') == 'step'
    current.screenshot(path=str(ROOT / 'outputs/background-queue-validation/clone-preparing.png'))
    with current.expect_request('**/api/clone/compile-prompt'):
        pending_compiles[0].fulfill(json={'prompt':'preserve <Video 1>', 'optimizer':{'source':'template'}, 'manifest':[]})
    wait_routes(current, pending_compiles, 2)
    pending_compiles[1].fulfill(json={'prompt':'preserve <Video 1>', 'optimizer':{'source':'template'}, 'manifest':[]})
    current.wait_for_function('window.__payloads.length === 2 && window.__queue.rows().length === 0')
    saved = current.evaluate("JSON.parse(localStorage.getItem('minimax-cloud-h3-tasks'))")
    assert {row['cloneRequest']['user_prompt'] for row in saved} == {'第一项克隆 <Video 1>', '第二项克隆 <Video 1>'}
    assert frame.locator('#supplement').input_value() == '第二项克隆 <Video 1>'
    assert not errors, errors


def test_image_editor_snapshots_before_service_check_and_accepts_multiple_jobs(page):
    current, base, errors = page
    status_requests, submitted = [], []

    def api(route):
        path = urlparse(route.request.url).path
        if path == '/api/status':
            status_requests.append(route)
        elif path == '/api/image-studio/jobs' and route.request.method == 'POST':
            submitted.append(route.request.post_data_json)
            route.fulfill(json={'id':'image-' + str(len(submitted)), 'status':'queued'})
        else:
            route.fulfill(json={'jobs': [], 'images': [], 'ready': True})

    current.route('**/api/**', api)
    current.goto(base + '/image-page')
    current.locator('#prompt-editor').fill('第一张图片')
    with current.expect_request('**/api/status'):
        current.locator('#generate').click()
    wait_routes(current, status_requests, 1)
    current.locator('#prompt-editor').fill('第二张图片')
    status_requests[0].fulfill(json={})
    current.wait_for_function('!document.querySelector("#generate").disabled')
    with current.expect_request('**/api/status'):
        current.locator('#generate').click()
    wait_routes(current, status_requests, 2)
    status_requests[1].fulfill(json={})
    current.wait_for_function('!document.querySelector("#generate").disabled')
    assert [row['prompt'] for row in submitted] == ['第一张图片', '第二张图片']
    assert current.locator('[data-image-step]').all_text_contents() == ['准备提示词', '模型与素材', '图片生成', '保存结果']
    assert not errors, errors
