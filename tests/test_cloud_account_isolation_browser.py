"""双账号切换、迟到云返回、离线作品及退出登录的隔离验收；不发生成请求。"""

import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from tests.test_task_recovery_browser import Handler  # noqa: E402


class AccountHandler(Handler):
    engine = "platform_h3"
    extra_bridge = """<script>
    const baseInvoke=__TAURI__.core.invoke;window.holdAlice=false;window.delayedJobs=[];window.companyHistoryCalls=0;
    __TAURI__.core.invoke=async(name,args={})=>{
      if(name==='platform_service_config')return {base_url:'https://scope.test'};
      if(name==='cloud_h3_history'){companyHistoryCalls++;return {items:[{id:'company-private',status:'succeeded'}]};}
      if(name==='platform_http'){
        const owner=(args.headers?.Authorization||'').replace('Bearer token-','');
        if(args.path==='/auth/login'){const data=JSON.parse(args.body),id=data.username;return {status:200,body:{user:{id,username:id},access_token:'token-'+id,refresh_token:'fake-refresh-'+id}};}
        if(args.path==='/auth/logout')return {status:200,body:{}};
        if(args.path==='/me')return {status:200,body:{id:owner,username:owner}};
        if(args.path==='/wallet')return {status:200,body:{available:100,reserved:0}};
        if(args.path==='/jobs'){
          const result={status:200,body:[{id:'server-'+owner,status:'queued',created_at:new Date().toISOString(),resolution:'480P',ratio:'16:9',duration:5}]};
          if(holdAlice&&owner==='alice')return new Promise(resolve=>delayedJobs.push(()=>resolve(result)));
          return result;
        }
        if(args.path.startsWith('/jobs/'))return {status:200,body:{id:args.path.split('/').pop(),status:'queued',resolution:'480P',ratio:'16:9',duration:5}};
        return {status:200,body:[]};
      }
      return baseInvoke(name,args);
    };</script>"""


def test_logged_user_task_history_cache_and_downloaded_files_are_isolated():
    AccountHandler.state = {
        "cloudTasks": [
            {
                "id": "cache-" + owner,
                "provider": "platform",
                "ownerId": owner,
                "cloud": True,
                "status": "done",
                "created_at": time.time(),
                "filename": owner + ".mp4",
                "localPath": "C:/test/" + owner + ".mp4",
                "output": "https://scope.test/" + owner + ".mp4",
                "prompt": owner + " private prompt",
                "clone": True,
                "cloneRequest": {
                    "input_mode": "materials",
                    "reference_mode": "prompt_video",
                    "reference_images": [],
                    "prompt": owner + " private prompt",
                },
            }
            for owner in ["alice", "bob"]
        ]
        + [
            {
                "id": "company-other",
                "provider": "personal",
                "cloud": True,
                "status": "done",
                "recovered": True,
                "filename": "company.mp4",
                "localPath": "C:/test/company.mp4",
            }
        ]
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), AccountHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 820})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("""if(!sessionStorage.getItem('fixtureInitialized')){
              sessionStorage.setItem('fixtureInitialized','true');sessionStorage.setItem('minimax-platform-user-id','alice');
              sessionStorage.setItem('minimax-platform-access','token-alice');}""")
            page.route("http://127.0.0.1:7860/**", lambda route: route.abort())
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.wait_for_function(
                'window.__recovery?.ready && sessionStorage.getItem("minimax-platform-user-id")==="alice"'
            )
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator(".task-card")).to_have_count(2)
            assert (
                page.locator(".task-list").evaluate('n=>n.textContent.includes("bob")')
                is False
            )
            page.locator('.dock [data-target="works"]').click()
            expect(page.locator(".work-card")).to_have_count(1)
            expect(page.locator(".work-card")).to_contain_text("alice.mp4")
            page.locator(".work-card").click()
            expect(page.locator(".inspector-title")).to_have_text("alice.mp4")
            page.locator('.dock [data-target="clone"]').click()
            clone = page.frame_locator(".clone-center-frame")
            expect(clone.locator("#queue .job")).to_have_count(1)
            clone.locator("#queue .job").first.click()
            expect(clone.locator("#resultVideo")).to_be_visible()
            # A 的迟到列表返回与正在查看的作品都不能串到 B。
            page.evaluate(
                """()=>{holdAlice=true;window.oldRead=__recovery.loadTasks();}"""
            )
            page.wait_for_function("delayedJobs.length>0")
            page.evaluate("()=>__recovery.platformApi.login('bob','fixture',false)")
            expect(page.locator(".inspector-title")).to_have_text("未选择作品")
            expect(clone.locator("#resultVideo")).not_to_be_visible()
            assert clone.locator("#resultVideo").evaluate(
                'node=>!node.hasAttribute("src")'
            )
            page.evaluate(
                """async()=>{holdAlice=false;delayedJobs.splice(0).forEach(done=>done());await oldRead;await __recovery.loadTasks();}"""
            )
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator(".task-card")).to_have_count(2)
            assert (
                page.locator(".task-list").evaluate(
                    'n=>n.textContent.includes("alice")'
                )
                is False
            )
            assert (
                page.locator(".task-list").evaluate(
                    'n=>n.textContent.includes("company")'
                )
                is False
            )
            rows = page.evaluate(
                'JSON.parse(localStorage.getItem("minimax-cloud-h3-tasks"))'
            )
            assert not any(
                row["id"] == "server-alice" and row.get("ownerId") == "bob"
                for row in rows
            )
            assert not any(row["id"] == "company-private" for row in rows)
            page.locator('.dock [data-target="works"]').click()
            expect(page.locator(".work-card")).to_have_count(1)
            expect(page.locator(".work-card")).to_contain_text("bob.mp4")
            page.reload()
            page.wait_for_function("window.__recovery?.ready")
            expect(page.locator(".work-card")).to_have_count(1)
            expect(page.locator(".work-card")).to_contain_text("bob.mp4")
            page.evaluate("()=>__recovery.platformApi.logout()")
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator(".task-card")).to_have_count(0)
            page.locator('.dock [data-target="works"]').click()
            expect(page.locator(".work-card")).to_have_count(0)
            assert page.evaluate("companyHistoryCalls") == 0
            assert not errors, errors
            output = ROOT / "outputs/cloud-account-isolation"
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / "logged-out.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
