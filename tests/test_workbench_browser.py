"""可重复的桌面前端验收；使用隔离的 251 条作品和真实 API/FFmpeg。

运行：python tests/test_workbench_browser.py
需要 Playwright 和本机 Edge；不启动生成模型，不接触用户作品。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
import tempfile


def main():
    # 必须在 import app.server 前隔离全局 JobManager 的初始化。
    isolated_database = tempfile.TemporaryDirectory()
    os.environ["MINIMAX_JOB_DATABASE_FILE"] = str(Path(isolated_database.name) / "initial.sqlite3")
    from playwright.sync_api import sync_playwright
    from tests.test_workbench_performance import WorkbenchPaginationTests

    fixture = WorkbenchPaginationTests()
    fixture.setUp()
    artifacts = ROOT / ".tmp/workbench-performance"
    artifacts.mkdir(parents=True, exist_ok=True)
    sample = fixture.root / "sample.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=1", "-y", str(sample)], check=True, capture_output=True)
    sample_bytes = sample.read_bytes()
    for index in range(251):
        path = fixture.output / f"clip_{index:03d}.mp4"
        path.write_bytes(sample_bytes)
        os.utime(path, (1700000000 + index, 1700000000 + index))
    from app.thumbnails import video_thumbnail
    thumb_patch = patch("app.server.video_thumbnail", side_effect=lambda source: video_thumbnail(source, fixture.root / "thumbnails"))
    thumb_patch.start()
    bridge = """<script>
    window.__serviceRunning = true;
    window.__installPath = 'C:/install/minimax';
    window.__rejectBind = false;
    window.__assistantEnabled = JSON.parse(localStorage.getItem('__testAssistantEnabled') || 'true');
    window.__commands = [];
    window.__TAURI__ = { core: { invoke: async (command, args) => {
      window.__commands.push(command);
      if (command === 'set_default_steps' && window.__failSettings) throw new Error('测试保存失败');
      if (command === 'optimize_assistant_prompt') { window.__lastOptimizeRequest = args.request; await new Promise(r => setTimeout(r, 200)); if (args.request.model === 'fail-model') throw new Error('测试接口不可用'); if(args.request.mode==='references') return {prompt:'subject_definitions:\\n<Subject 1> is the walker from <Video 1>.\\n<Video 1> supplies the walking motion.\\nsummary:\\n[reference generation] <Subject 1> walks using <Video 1>.\\nretention_analysis:\\n<Subject 1>: attribute_transfer — use visible movement.\\n<Video 1>: attribute_transfer — use timing.\\ndetailed_description:\\n[Shot 1] The walker moves forward as the camera tracks right.\\noverall_soundscape:\\nFootsteps.\\nnon_diegetic_music:\\nN/A',plan:{asset_roles:[]}}; const first=args.request.manifest?.some(x=>x.role==='first_frame'); return {prompt:(first?'For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\\n\\n':'')+'integrated_multimodal_description: [Shot 1] A cat walks using <Picture 1>.\\noverall_soundscape: Footsteps.\\nnon_diegetic_music: N/A',plan:{asset_roles:[]}}; }
      if (command === 'fetch_assistant_models') return {normalizedBaseUrl:args.request.baseUrl,models:['test-model'],message:'已连接'};
      if (command === 'protect_assistant_key') return 'encrypted-test-only';
      if (command === 'unprotect_assistant_key') return 'test-only';
      if (command === 'get_assistant_settings') return {enabled:window.__assistantEnabled};
      if (command === 'set_assistant_enabled') { window.__assistantEnabled = args.enabled; localStorage.setItem('__testAssistantEnabled', JSON.stringify(args.enabled)); return {enabled:window.__assistantEnabled}; }
      if (command === 'service_status') return { running:window.__serviceRunning, message:'隔离验收服务' };
      if (command === 'list_local_works') return window.__serviceRunning
        ? fetch('/test/local-works?' + new URLSearchParams({offset:args.offset,limit:args.limit,order:args.order,query:args.query})).then(r=>r.json())
        : {items:[{id:'file:offline.mp4',filename:'offline.mp4',localPath:'C:/install/minimax/outputs/web/offline.mp4',offline:true}],total:1,offset:0,limit:args.limit};
      if (command === 'start_service') { window.__serviceRunning = true; return {status:{running:true,message:'隔离验收服务'}}; }
      if (command === 'stop_service') throw new Error('测试停止失败：权限不足');
      if (command === 'get_panel_settings') return { default_steps:12, preflight_enabled:true, acceleration_mode:'sage_attention', prestart_comfyui:false };
      if (command === 'get_update_settings') return {policy:new URLSearchParams(location.search).get('update-policy') || 'manual',networkMode:'automaticProxy',manualProxyUrl:'http://127.0.0.1:7890',releaseUrl:'https://api.github.com/repos/luojiang419/minimax-h3-workbench-releases/releases/latest'};
      if (command === 'check_workbench_update') return {currentVersion:'0.4.4',latestVersion:'0.4.5',available:true,downloaded:true,notes:'测试更新说明',message:'更新已下载，可以安装'};
      if (command === 'install_workbench_update') return {};
      if (command === 'run_update_session') return {};
      if (command === 'api_status') return fetch('/api/status').then(r=>r.json());
      if (command === 'system_resources') return fetch('/api/resources').then(r=>r.json());
      if (command === 'storage_paths') return {output:'测试目录',database:'测试数据库'};
      if (command === 'install_directory_status') return {path:window.__installPath,source:'manual'};
      if (command === 'inspect_install_directory') return args.path === 'C:/parent' ? ['C:/parent/MiniMax H3','C:/parent/minimax-alt'] : ['C:/install/minimax'];
      if (command === 'bind_install_directory') { if (window.__rejectBind) throw new Error('请先停止当前服务'); window.__installPath = args.path; return {path:args.path,source:'manual'}; }
      if (command === 'detect_install_directories') return ['C:/install/minimax'];
      if (command === 'reference_image_cache_status') return {buckets:[]};
      return {};
    } } };
    window.__TAURI__.event = { listen: async (_name, callback) => { window.__updateListener = callback; return () => {}; } };
    window.__perf = {longTasks:[]};
    new PerformanceObserver(list => window.__perf.longTasks.push(...list.getEntries().map(e => e.duration))).observe({type:'longtask',buffered:true});
    </script>"""
    request_counts = {}
    controls = {"slow": False, "fail": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = urlparse(self.path).path
            request_counts[path] = request_counts.get(path, 0) + 1
            if path == "/test/local-works":
                response = fixture.client.get(self.path.replace("/test/local-works", "/api/works/page", 1))
                data, content_type, status = response.content, response.headers.get("content-type", "application/json"), response.status_code
            elif path.startswith("/api/"):
                if path == "/api/status":
                    data = json.dumps({"ready": True, "works_count": 251, "queue": {}}).encode()
                    content_type, status = "application/json", 200
                elif path == "/api/resources":
                    data = json.dumps({"memory": {"used_gb": 8, "total_gb": 32}, "gpu": []}).encode()
                    content_type, status = "application/json", 200
                else:
                    if path == "/api/works/page" and controls["slow"]:
                        time.sleep(1)
                    if path == "/api/works/page" and controls["fail"]:
                        data, content_type, status = b'{"detail":"test unavailable"}', "application/json", 503
                    else:
                        response = fixture.client.get(self.path)
                        data, content_type, status = response.content, response.headers.get("content-type", "application/json"), response.status_code
            elif path.startswith("/outputs/"):
                data, content_type, status = sample_bytes, "video/mp4", 200
            else:
                source = ROOT / "desktop-workbench/src" / (path.lstrip("/") or "index.html")
                if not source.is_file():
                    self.send_error(404)
                    return
                data = source.read_bytes()
                content_type = "text/html" if source.suffix == ".html" else "text/javascript"
                if source.suffix == ".html":
                    data = data.replace(b"<head>", ("<head>" + bridge).encode())
                if source.name == "demo-runtime.js":
                    data = data.replace(b'const LOCAL_API = "http://127.0.0.1:7860";', b'const LOCAL_API = location.origin;')
                status = 200
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def do_DELETE(self):
            response = fixture.client.delete(self.path)
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(response.content)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            response = fixture.client.post(self.path, content=body, headers={"Content-Type": self.headers["Content-Type"]}) if self.path == "/api/reference-thumbnail" else None
            if response is None:
                self.send_error(400)
                return
            self.send_response(response.status_code)
            self.send_header("Content-Type", response.headers.get("content-type"))
            self.end_headers()
            self.wfile.write(response.content)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    results = {}
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 820})
            errors = []
            page.on("pageerror", lambda error: errors.append(f"{error}\n{getattr(error, 'stack', '')}"))
            page.goto(f"http://127.0.0.1:{server.server_port}")
            if '--assistant-toggle-only' in sys.argv:
                page.locator('.dock [data-target="settings"]').click()
                page.locator('.settings-nav [data-setting="assistant"]').click()
                page.wait_for_function("!document.querySelector('.assistant-master-toggle').disabled")
                assert page.locator('.assistant-master-toggle').get_attribute('aria-checked') == 'true'
                page.locator('.assistant-master-toggle').click()
                page.wait_for_function("document.querySelector('.assistant-master-toggle').getAttribute('aria-checked') === 'false' && !document.querySelector('.assistant-master-toggle').disabled")
                assert 'off' in (page.locator('.assistant-master-toggle').get_attribute('class') or '').split()
                page.screenshot(path=str(artifacts / 'assistant-toggle-disabled.png'))
                before = page.evaluate("window.__commands.filter(x=>x==='optimize_assistant_prompt' || x==='optimize_local_qwen_prompt').length")
                page.locator('.dock [data-target="workbench"]').click()
                page.locator('.work-prompt').fill('Codex 已编写的原始提示词')
                toggle_submissions = []
                def submit_without_generation(route):
                    toggle_submissions.append(route.request.post_data_buffer or b'')
                    route.fulfill(status=200, content_type="application/json", body='{"id":"assistant-toggle-test"}')
                page.route("**/api/preflight", lambda route: route.fulfill(status=200, content_type="application/json", body='{"summary":"测试预检通过"}'))
                page.route("**/api/generate-upload", submit_without_generation)
                page.locator('.generate').click()
                page.wait_for_function("!document.querySelector('.generate').disabled && document.querySelector('.compiled-prompt').value === 'Codex 已编写的原始提示词'")
                after = page.evaluate("window.__commands.filter(x=>x==='optimize_assistant_prompt' || x==='optimize_local_qwen_prompt').length")
                assert after == before
                assert len(toggle_submissions) == 1
                assert 'Codex 已编写的原始提示词'.encode() in toggle_submissions[0]
                page.reload()
                page.locator('.dock [data-target="settings"]').click()
                page.locator('.settings-nav [data-setting="assistant"]').click()
                page.wait_for_function("!document.querySelector('.assistant-master-toggle').disabled")
                assert page.locator('.assistant-master-toggle').get_attribute('aria-checked') == 'false'
                page.locator('.assistant-master-toggle').click()
                page.wait_for_function("document.querySelector('.assistant-master-toggle').getAttribute('aria-checked') === 'true' && !document.querySelector('.assistant-master-toggle').disabled")
                page.reload()
                page.locator('.dock [data-target="settings"]').click()
                page.locator('.settings-nav [data-setting="assistant"]').click()
                page.wait_for_function("!document.querySelector('.assistant-master-toggle').disabled")
                assert page.locator('.assistant-master-toggle').get_attribute('aria-checked') == 'true'
                page.screenshot(path=str(artifacts / 'assistant-toggle-enabled.png'))
                assert not errors, errors
                print(json.dumps({'default_enabled': True, 'disabled_prompt_submitted': True, 'model_calls': after - before, 'reload_restored_disabled': True, 'reenabled_and_restored': True}, ensure_ascii=False))
                browser.close()
                return
            auto_update_page = browser.new_page(viewport={"width": 1280, "height": 820})
            auto_update_page.goto(f"http://127.0.0.1:{server.server_port}/?update-policy=automatic")
            auto_update_page.locator('.workbench-update-modal .apply').wait_for()
            assert auto_update_page.evaluate("window.__commands.filter(command => command === 'check_workbench_update').length") == 1
            assert auto_update_page.locator('.title-update-check').evaluate("button => button.classList.contains('has-update')")
            auto_update_page.locator('.workbench-update-modal .later').click()
            auto_update_page.locator('.workbench-update-modal').wait_for(state='detached')
            auto_update_page.close()
            update_page = browser.new_page(viewport={"width": 620, "height": 430})
            update_page.goto(f"http://127.0.0.1:{server.server_port}/updater.html")
            update_page.wait_for_function("window.__commands.includes('run_update_session')")
            update_page.evaluate("window.__updateListener({payload:{stepIndex:2,progressPercent:60,stepLabel:'安装新版本',message:'正在写入更新文件 3/5',isError:false,isSuccess:false}})")
            assert update_page.locator('#percent').inner_text() == '60%'
            update_page.screenshot(path=str(artifacts / 'updater-window-desktop.png'))
            update_page.set_viewport_size({"width": 520, "height": 390})
            update_page.screenshot(path=str(artifacts / 'updater-window-compact.png'))
            update_page.close()
            expected_version = json.loads((ROOT / 'desktop-workbench/src-tauri/tauri.conf.json').read_text(encoding='utf-8'))['version']
            assert page.locator('.brand-version').inner_text() == f'v{expected_version}'
            assert page.locator('.title-update-check').is_visible()
            page.wait_for_function("document.querySelectorAll('.resolution-select option').length === 82")
            resolution_values = page.locator('.resolution-select option').evaluate_all("options => options.map(option => option.value)")
            assert resolution_values[0] == '0.2MP 21:9 - 672x288'
            assert '0.98MP 16:9 - 1344x768 (H3 原生上限)' in resolution_values
            assert '1.03MP 9:16 - 768x1344 (768P)' in resolution_values
            assert resolution_values[-1] == '2.0MP 9:16 - 1088x1920 (高显存实验)'
            if os.environ.get('MINIMAX_RECENT_TASK_SMOKE') == '1':
                recent = page.locator('.activity-row').filter(has_text='已完成').first
                recent.wait_for()
                recent.click()
                page.locator('.player-modal.open').wait_for()
                filename = page.locator('.works-search').input_value()
                assert filename and page.locator('.player-title').inner_text() == filename
                assert page.locator('.work-card.selected').count() == 1
                assert page.locator('.page[data-page="works"].active').count() == 1
                page.locator('.player-modal .modal-close').click()
                clear_search = page.locator('.works-search-clear')
                assert clear_search.is_visible()
                clear_search.click()
                page.wait_for_function("document.querySelectorAll('.work-card').length === 24")
                assert page.locator('.works-search').input_value() == ''
                assert clear_search.is_hidden()
                assert page.locator('.works-search').evaluate("element => element === document.activeElement")
                page.locator('.dock [data-target="overview"]').click()
                second = page.locator('.activity-row').filter(has_text='已完成').nth(1)
                second.focus()
                second.press('Enter')
                page.locator('.player-modal.open').wait_for()
                assert page.locator('.works-search').input_value() == 'clip_249.mp4'
                assert page.locator('.works-search-clear').is_visible()
                assert page.locator('.player-title').inner_text() == 'clip_249.mp4'
                print(json.dumps({'recent_task_opens_work': filename, 'javascript_errors': errors}, ensure_ascii=False))
                assert not errors, errors
                browser.close()
                return
            page.wait_for_function("document.querySelectorAll('.activity-thumb img.is-loaded').length === 3")
            assert page.locator('.quick-icon').count() == 4
            page.screenshot(path=str(artifacts / 'overview-recent-tasks.png'))
            page.screenshot(path=str(artifacts / 'version-title-desktop.png'))
            page.set_viewport_size({"width": 560, "height": 520})
            assert page.locator('.brand-version').is_visible()
            assert page.locator('.theme-switch').is_visible()
            page.screenshot(path=str(artifacts / 'version-title-compact.png'))
            page.set_viewport_size({"width": 1280, "height": 820})
            page.locator('.title-update-check').click()
            page.locator('.workbench-update-modal .apply').wait_for()
            assert page.locator('.title-update-check').evaluate("button => button.classList.contains('has-update')")
            assert '发现新版本' in page.locator('.title-update-check').get_attribute('title')
            page.screenshot(path=str(artifacts / 'update-ready-desktop.png'))
            page.set_viewport_size({"width": 560, "height": 520})
            assert page.locator('.title-update-check').is_visible()
            assert page.locator('.workbench-update-modal .apply').is_visible()
            assert page.locator('.workbench-update-modal .later').is_visible()
            page.screenshot(path=str(artifacts / 'update-ready-compact.png'))
            page.set_viewport_size({"width": 1280, "height": 820})
            page.locator('.workbench-update-modal .later').click()
            page.locator('.workbench-update-modal').wait_for(state='detached')
            page.locator('.title-update-check').click()
            page.locator('.workbench-update-modal .apply').wait_for()
            page.locator('.workbench-update-modal .apply').click()
            page.wait_for_function("window.__commands.includes('install_workbench_update')")
            page.locator('.workbench-update-modal .later').click()
            page.locator('.dock [data-target="settings"]').click()
            page.locator('.settings-nav [data-setting="storage"]').click()
            page.wait_for_function("document.querySelector('.install-directory-input').value === 'C:/install/minimax'")
            page.locator('.install-directory-input').fill('C:/parent')
            page.locator('.install-directory-apply').click()
            page.wait_for_function("document.querySelector('.install-directory-candidates').options.length === 2")
            page.locator('.install-directory-candidates').select_option('C:/parent/minimax-alt')
            page.locator('.install-directory-apply').click()
            page.wait_for_function("document.querySelector('.install-directory-input').value === 'C:/parent/minimax-alt'")
            page.locator('.install-directory-detect').click()
            page.wait_for_function("document.querySelector('.install-directory-input').value === 'C:/install/minimax'")
            page.evaluate("localStorage.setItem('minimax-current-job', 'job-keep')")
            page.locator('.install-directory-detect').click()
            page.wait_for_function("!document.querySelector('.install-directory-detect').disabled")
            assert page.evaluate("localStorage.getItem('minimax-current-job')") == 'job-keep'
            page.evaluate('window.__rejectBind = true')
            page.locator('.install-directory-input').fill('C:/parent')
            page.locator('.install-directory-apply').click()
            page.locator('.install-directory-candidates').select_option('C:/parent/MiniMax H3')
            page.locator('.install-directory-apply').click()
            page.wait_for_function("document.querySelector('.install-directory-state').textContent.includes('请先停止当前服务')")
            page.evaluate('window.__rejectBind = false')
            page.locator('.install-directory-detect').click()
            page.wait_for_function("document.querySelector('.install-directory-input').value === 'C:/install/minimax'")
            page.screenshot(path=str(artifacts / 'install-directory-desktop.png'))
            page.set_viewport_size({"width": 560, "height": 520})
            page.locator('.install-directory-apply').scroll_into_view_if_needed()
            page.locator('.install-directory-apply').click()
            page.wait_for_function("!document.querySelector('.install-directory-apply').disabled")
            page.screenshot(path=str(artifacts / 'install-directory-mobile.png'))
            page.set_viewport_size({"width": 1280, "height": 820})
            results['install_directory_settings'] = True
            from PIL import Image
            reference = fixture.root / "reference.jfif"
            Image.new("RGB", (1600, 1200), "teal").save(reference, format="JPEG")
            if '--audit-only' in sys.argv:
                from tests.workbench_audit_checks import run_audit
                print(json.dumps(run_audit(page, fixture, reference), ensure_ascii=False, indent=2))
                assert not errors, errors
                browser.close()
                return
            page.locator('.dock [data-target="workbench"]').click()
            with page.expect_file_chooser() as chooser:
                page.locator('.asset.add-asset').click()
            chooser.value.set_files([str(reference), str(sample)])
            page.wait_for_function("document.querySelectorAll('.asset-preview img').length === 2 && [...document.querySelectorAll('.asset-preview img')].every(i => i.naturalWidth > 0)")
            assert page.locator('.asset-grid video').count() == 0
            with page.expect_file_chooser() as chooser:
                page.locator('.asset.add-asset').click()
            chooser.value.set_files(str(reference))
            page.wait_for_function("document.querySelectorAll('.asset-preview img').length === 3")
            prompt = page.locator('.work-prompt')
            prompt.fill('@')
            prompt.press('ArrowDown')
            prompt.press('Enter')
            assert prompt.input_value() == '<Video 1> '
            prompt.fill('@P')
            prompt.press('ArrowUp')
            prompt.press('Enter')
            assert prompt.input_value() == '<Picture 2> '
            prompt.fill('@')
            assert page.locator('.mention-menu.open img').count() == 3
            page.screenshot(path=str(artifacts / "reference-menu.png"))
            page.locator('.mention-menu button').first.click()
            assert prompt.input_value() == '<Picture 1> '
            cards = page.locator('.reference-asset')
            first_id = cards.first.get_attribute('data-asset-id')
            cards.first.drag_to(cards.last)
            assert cards.last.get_attribute('data-asset-id') == first_id
            assert prompt.input_value() == '<Picture 2> '
            assert page.locator('.asset-number').all_text_contents() == ['V1','P1','P2']
            prompt.fill('@不存在')
            assert '没有匹配素材' in page.locator('.mention-menu').inner_text()
            prompt.press('Escape')
            assert not page.locator('.mention-menu').is_visible()
            prompt.fill('')
            page.locator('[aria-label="移除P2"]').click()
            results['reference_drag_and_keyboard_menu'] = True
            page.locator('[data-work-mode="keyframes"]').click()
            assert page.locator('[data-work-mode="keyframes"]').get_attribute('aria-pressed') == 'true'
            assert page.locator('.asset[data-frame-role]').count() == 2
            for role in ('first_frame', 'last_frame'):
                with page.expect_file_chooser() as chooser:
                    page.locator(f'.add-asset[data-frame-role="{role}"]').click()
                chooser.value.set_files(str(reference))
            page.wait_for_function("document.querySelectorAll('.asset-preview img').length === 2")
            page.locator('[data-work-mode="references"]').click()
            assert page.locator('.reference-asset').count() == 2
            page.locator('[aria-label="移除P1"]').click()
            assert page.locator('.reference-asset').count() == 1
            page.locator('[data-work-mode="keyframes"]').click()
            assert page.locator('.reference-asset').count() == 2
            assert page.locator('[data-work-mode="keyframes"]').evaluate("e => e.classList.contains('active')")
            assert not page.locator('[data-work-mode="references"]').evaluate("e => e.classList.contains('active')")
            page.wait_for_timeout(100)
            page.screenshot(path=str(artifacts / "asset-keyframes.png"))
            results['asset_thumbnails_and_mode_switch'] = True
            page.locator('.dock [data-target="works"]').click()
            page.wait_for_function("document.querySelectorAll('.work-card').length === 24")
            page.wait_for_function("document.querySelector('.works-grid img')?.naturalWidth > 0")
            assert page.locator('.works-grid video, .task-list video').count() == 0
            page.screenshot(path=str(artifacts / "works-desktop.png"))
            for size in (12, 48, 100, 24):
                page.locator('.works-page-size').select_option(str(size))
                page.wait_for_function(f"document.querySelectorAll('.work-card').length === {size}")
                page.locator('[data-works-page="last"]').click()
                page.wait_for_function("document.querySelector('[data-works-page=last]').disabled && !document.querySelector('.refresh-works').disabled")
                assert "clip_000" in page.locator('.work-card').last.inner_text()
                page.locator('[data-works-page="first"]').click()
                page.wait_for_function(f"document.querySelectorAll('.work-card').length === {size}")
            results["pagination_sizes"] = [12, 24, 48, 100]
            page.locator('.works-search').fill("素材 0")
            page.wait_for_function("document.querySelectorAll('.work-card').length === 1")
            assert "clip_000" in page.locator('.work-card').inner_text()
            page.locator('.works-search').fill("absent-result")
            page.wait_for_function("document.querySelector('.works-empty')?.textContent.includes('没有匹配')")
            page.locator('.works-search').fill("")
            page.wait_for_function("document.querySelectorAll('.work-card').length === 24")
            page.locator('.work-card').first.click()
            selected = page.locator('.inspector-title').inner_text()
            page.evaluate("window.__firstCard = document.querySelector('.work-card')")
            # 普通离开/返回和后台刷新必须保留节点与详情。
            page.locator('.dock [data-target="settings"]').click()
            page.locator('.dock [data-target="works"]').click()
            page.wait_for_timeout(300)
            assert page.evaluate("window.__firstCard === document.querySelector('.work-card')")
            assert page.locator('.inspector-title').inner_text() == selected
            page.locator('.work-image').first.dblclick()
            page.locator('.player-toggle').click()
            page.wait_for_function("document.querySelector('.fullscreen-stage video').currentTime > 0")
            page.keyboard.press("Escape")
            assert page.locator('.fullscreen-stage video').count() == 0
            results["playback_release"] = True
            controls["slow"] = True
            page.locator('.works-search').fill("素材 1")
            page.wait_for_timeout(300)
            page.locator('.works-search').fill("素材 0")
            started = time.perf_counter()
            page.locator('.dock [data-target="settings"]').click()
            results["navigation_during_slow_api_ms"] = round((time.perf_counter() - started) * 1000, 1)
            page.wait_for_timeout(1300)
            assert page.locator('[data-page="settings"]').evaluate("e => e.classList.contains('active')")
            controls["slow"] = False
            page.locator('.dock [data-target="works"]').click()
            page.locator('.refresh-works').click()
            page.wait_for_function("document.querySelectorAll('.work-card').length === 1")
            assert "clip_000" in page.locator('.work-card').inner_text()
            controls["fail"] = True
            page.locator('.refresh-works').click()
            page.wait_for_function("!document.querySelector('.refresh-works').disabled")
            assert page.locator('.work-card').count() == 1
            controls["fail"] = False
            page.locator('.refresh-works').click()
            page.wait_for_function("!document.querySelector('.refresh-works').disabled")
            page.locator('.works-search').fill("")
            page.wait_for_function("document.querySelectorAll('.work-card').length === 24")
            page.locator('.works-page-size').select_option("100")
            page.wait_for_function("document.querySelectorAll('.work-card').length === 100")
            page.locator('.dock [data-target="workbench"]').click()
            page.wait_for_function("document.querySelectorAll('.task-card').length === 100")
            assert page.locator('.task-list video').count() == 0
            from app.jobs import Job
            from dataclasses import asdict
            active = Job(id="active-test-job", status="running")
            fixture.manager._jobs[active.id] = active
            fixture.store.save(asdict(active))
            page.locator('.refresh-tasks').click()
            page.wait_for_function("document.querySelector('[data-job-id=active-test-job] .task-menu-trigger')")
            page.locator('[data-job-id="active-test-job"] .task-menu-trigger').click()
            assert page.locator('.task-menu-panel button', has_text='取消任务').is_visible()
            page.keyboard.press('Escape')
            page.locator('.task-card.can-preview:not([data-job-id="active-test-job"])').first.click()
            page.wait_for_function("document.querySelector('.preview-media').currentTime > 0")
            playing_source = page.locator('.preview-media').get_attribute('src')
            active.status = "done"
            active.output = "/outputs/clip_250.mp4"
            active.updated_at = time.time()
            fixture.store.save(asdict(active))
            page.locator('.refresh-tasks').click()
            page.wait_for_function("document.querySelector('[data-job-id=active-test-job] .task-meta').textContent.includes('已完成')")
            assert page.locator('.preview-media').get_attribute('src') == playing_source
            results["task_completion_preserves_preview"] = True
            page.screenshot(path=str(artifacts / "workbench.png"))
            page.locator('.dock [data-target="works"]').click()
            scroll = page.evaluate("""async () => {
              const panel = document.querySelector('[data-page=works]');
              const gaps = []; let previous = performance.now();
              for(let i=0; i<90; i++) {
                await new Promise(requestAnimationFrame);
                const now = performance.now(); gaps.push(now-previous); previous = now;
                panel.scrollTop += 35;
              }
              gaps.sort((a,b)=>a-b);
              return {p95_ms:gaps[Math.floor(gaps.length*0.95)], max_ms:Math.max(...gaps)};
            }""")
            results["scroll_100_cards"] = scroll
            for theme in ("ivory", "pure", "night"):
                page.evaluate("theme => { localStorage.setItem('minimax-theme',theme); const root=document.querySelector('#minimax-plan'); root.classList.toggle('theme-ivory',theme==='ivory'); root.classList.toggle('theme-pure',theme==='pure'); document.querySelector('[data-page=works]').scrollTop=0; }", theme)
                page.screenshot(path=str(artifacts / f"works-{theme}.png"))
            page.set_viewport_size({"width": 560, "height": 520})
            page.screenshot(path=str(artifacts / "works-compact.png"))
            assert page.locator('.works-page-size').is_visible()
            # 删除最后一个搜索结果，确认详情、空态和分页一起更新。
            page.locator('.works-search').fill("素材 0")
            page.wait_for_function("document.querySelectorAll('.work-card').length === 1")
            page.on("dialog", lambda dialog: dialog.accept())
            page.locator('.work-card button', has_text="删除").click()
            page.wait_for_function("document.querySelectorAll('.work-card').length === 0")
            assert "第 1 / 1 页" in page.locator('.works-page-info').inner_text()
            page.locator('.works-search').fill("")
            page.wait_for_function("document.querySelectorAll('.work-card').length === 100")
            page.locator('[data-works-page="last"]').click()
            page.wait_for_function("document.querySelectorAll('.work-card').length === 50")
            for index in range(1, 51):
                assert fixture.manager.delete_work(f"job-{index}")
            page.locator('.refresh-works').click()
            page.wait_for_function("document.querySelector('.works-page-info').textContent.includes('第 2 / 2 页') && !document.querySelector('.refresh-works').disabled")
            assert page.locator('.work-card').count() == 100
            results["empty_last_page_recovery"] = True
            page.evaluate("window.__serviceRunning = false")
            page.route("**/api/works/page?**", lambda route: route.abort())
            page.locator('.refresh-works').click()
            page.wait_for_function("document.querySelector('[data-page=works] .subtitle').textContent.includes('离线浏览')")
            assert page.locator('.works-start-service').is_hidden()
            assert page.locator('.work-card').count() == 1
            page.unroute("**/api/works/page?**")
            results["offline_works_browsing"] = True
            page.set_viewport_size({"width":1280,"height":820})
            page.evaluate("window.__serviceRunning = true")
            page.locator('.dock [data-target="overview"]').click()
            page.wait_for_function("!document.querySelector('.stop-service').disabled")
            page.locator('.stop-service').click()
            page.wait_for_function("!document.querySelector('.stop-service').disabled && document.querySelector('.hero-status p').textContent.includes('权限不足')")
            page.locator('.dock [data-target="settings"]').click()
            page.locator('.dock [data-target="overview"]').click()
            page.wait_for_timeout(200)
            assert '权限不足' in page.locator('.hero-status p').inner_text()
            results['stop_error_preserved'] = True
            from tests.workbench_audit_checks import run_audit
            results['functional_audit'] = run_audit(page, fixture, reference)
            results["long_tasks"] = page.evaluate("window.__perf.longTasks")
            results["javascript_errors"] = errors
            assert not errors, errors
            results["requests"] = request_counts
            browser.close()
        (artifacts / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in results.items() if key != "requests"}, ensure_ascii=False, indent=2))
    finally:
        server.shutdown()
        thumb_patch.stop()
        fixture.tearDown()
        isolated_database.cleanup()


if __name__ == "__main__":
    main()
