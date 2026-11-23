"""真实切页/重载、延迟下载与云历史补回；不发生成请求。"""

import json
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from tests.test_cloud_h3_browser import BRIDGE  # noqa: E402


class Handler(SimpleHTTPRequestHandler):
    state = {}
    engine = "compshare_h3"
    extra_bridge = ""

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT / "desktop-workbench/src"), **kw)

    def log_message(self, *a):
        pass

    def respond(self, data, kind="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        key = {
            "cloud-tasks": "cloudTasks",
            "remote-tasks": "remoteTasks",
            "node-sources": "nodeSources",
            "upscales": "upscales",
        }[data["kind"]]
        if "task" in data:
            task = data["task"]
            identity = "archiveKey" if key == "remoteTasks" else "id"
            previous = next(
                (
                    row
                    for row in self.state.get(key, [])
                    if row[identity] == task[identity]
                ),
                {},
            )
            self.state[key] = [
                row
                for row in self.state.get(key, [])
                if row[identity] != task[identity]
            ] + [{**previous, **task}]
            return self.respond({**previous, **task})
        self.state[key] = data["data"]
        self.respond({})

    def do_GET(self):
        if self.path == "/native-state":
            return self.respond(self.state)
        if self.path.startswith("/fixture-media"):
            return self.respond(
                (ROOT / "prototypes/clone-center/assets/sample.mp4").read_bytes(),
                "video/mp4",
            )
        if self.path == "/":
            bridge = (
                BRIDGE.replace(
                    "window.__engine = 'local'", f"window.__engine = '{self.engine}'"
                )
                + self.extra_bridge
                + """<script>
            const original=__TAURI__.core.invoke;window.statusFixture='running';window.downloadWaiters=[];window.paidSubmissions=0;
            const nativeState=()=>fetch('/native-state').then(r=>r.json());
            __TAURI__.core.convertFileSrc=()=>location.origin+'/fixture-media';
            __TAURI__.core.invoke=async(name,args={})=>{
              if(name==='restore_workbench_state')return nativeState();
              if(name==='upsert_workbench_task'||name==='persist_workbench_state')return fetch('/native-state',{method:'POST',body:JSON.stringify(args)}).then(r=>r.json());
              if(name==='cloud_h3_configured')return true;
              if(name==='cloud_h3_submit'){paidSubmissions++;throw Error('禁止真实生成');}
              if(name==='cloud_h3_history')return {items:[{id:'recovered-cloud',status:statusFixture,created_at:Date.now()/1000,resolution:'480P',duration:5,ratio:'16:9'}],total:1};
              if(name==='cloud_h3_task')return {task:{id:args.taskId,status:statusFixture,resolution:'480P',ratio:'16:9',duration:5,content:statusFixture==='succeeded'?{url:'https://cloud.test/'+args.taskId+'.mp4'}:{}}};
              if(name==='cloud_h3_download')return new Promise(resolve=>downloadWaiters.push(()=>resolve('C:/test/outputs/web/'+args.taskId+'.mp4')));
              if(name==='archive_node_work'){const task={...args.task,localPath:'C:/test/outputs/web/node.mp4',filename:'node.mp4'};return fetch('/native-state',{method:'POST',body:JSON.stringify({kind:'remote-tasks',task})}).then(r=>r.json());}
              if(name==='list_local_works'){const s=await nativeState();const rows=[...(s.cloudTasks||[]),...(s.remoteTasks||[])].filter(r=>r.localPath);return {items:rows,total:rows.length};}
              return original(name,args);
            };</script>"""
            )
            return self.respond(
                (ROOT / "desktop-workbench/src/index.html")
                .read_text(encoding="utf-8")
                .replace("<head>", "<head>" + bridge)
                .encode(),
                "text/html; charset=utf-8",
            )
        if self.path.startswith("/demo-runtime.js"):
            return self.respond(
                (
                    (ROOT / "desktop-workbench/src/demo-runtime.js").read_text(
                        encoding="utf-8"
                    )
                    + "\nwindow.__recovery={platformApi,remoteArchive,loadTasks,loadWorks,runtime,flushCloudTasks,get ready(){return taskStateReady}};"
                ).encode(),
                "text/javascript; charset=utf-8",
            )
        return super().do_GET()


def test_cloud_tasks_restore_before_polling_and_download_never_blocks_list():
    Handler.state = {
        "cloudTasks": [
            {
                "id": "disk-cloud",
                "provider": "personal",
                "personalScope": "fixture-personal-key",
                "localReceipt": True,
                "cloud": True,
                "status": "running",
                "created_at": time.time() - 50,
                "resolution": "480P",
                "duration": 5,
                "ratio": "16:9",
            }
        ]
    }
    Handler.state["cloudTasks"].append({**Handler.state["cloudTasks"][0],"id":"second-cloud"})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 820})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("http://127.0.0.1:7860/**", lambda route: route.abort())
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.wait_for_function("window.__recovery?.ready")
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator(".task-card")).to_have_count(2)
            page.evaluate(
                'async()=>{statusFixture="succeeded";await __recovery.loadTasks()}'
            )
            page.wait_for_function("downloadWaiters.length===2")
            expect(page.locator(".task-card").first).to_contain_text("已完成")
            page.locator('.dock [data-target="settings"]').click()
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator(".task-card")).to_have_count(2)
            page.evaluate("downloadWaiters.forEach(resolve=>resolve())")
            page.wait_for_function(
                'JSON.parse(localStorage.getItem("minimax-cloud-h3-tasks")).every(r=>r.localPath)'
            )
            page.wait_for_function(
                'fetch("/native-state").then(r=>r.json()).then(s=>s.cloudTasks.every(r=>r.localPath))'
            )
            page.evaluate(
                'async()=>{await __recovery.flushCloudTasks();localStorage.removeItem("minimax-cloud-h3-tasks")}'
            )
            page.reload()
            page.wait_for_function("window.__recovery?.ready")
            expect(page.locator(".task-card")).to_have_count(2)
            assert all(row.get("localPath") for row in Handler.state["cloudTasks"]), (
                Handler.state
            )
            assert page.evaluate("paidSubmissions") == 0
            assert page.evaluate("!__commands.includes('cloud_h3_history')")
            assert not any(row["id"]=="recovered-cloud" for row in Handler.state["cloudTasks"])
            assert not errors, errors
            output = ROOT / "outputs/task-recovery"
            output.mkdir(exist_ok=True, parents=True)
            page.wait_for_timeout(500)
            page.screenshot(path=str(output / "cloud-restart.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_node_saved_result_is_visible_after_restart_without_node():
    Handler.state = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 820})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("http://127.0.0.1:7860/**", lambda route: route.abort())
            page.route("http://node-offline.test:7890/**", lambda route: route.abort())
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.wait_for_function("window.__recovery?.ready")
            page.evaluate(
                'async()=>{const a=__recovery.remoteArchive;await a.watch("http://node-offline.test:7890");await a.remember("http://node-offline.test:7890","video",{id:"node-video",status:"done",output:"/outputs/node.mp4",prompt:"远程节点成片",duration:5});}'
            )
            page.wait_for_function(
                "__recovery.remoteArchive.rows().some(r=>r.localPath)"
            )
            page.wait_for_function(
                'fetch("/native-state").then(r=>r.json()).then(s=>s.remoteTasks?.some(r=>r.localPath))'
            )
            page.evaluate(
                'localStorage.removeItem("minimax-remote-node-tasks-v1");localStorage.removeItem("minimax-remote-node-sources-v1")'
            )
            page.reload()
            page.wait_for_function("window.__recovery?.ready")
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator(".task-list")).to_contain_text("已自动保存本机")
            page.locator('.dock [data-target="works"]').click()
            expect(page.locator(".work-card")).to_have_count(1)
            expect(page.locator(".work-card video")).to_have_attribute(
                "src", f"http://127.0.0.1:{server.server_port}/fixture-media"
            )
            assert not errors, errors
            output = ROOT / "outputs/task-recovery"
            output.mkdir(exist_ok=True, parents=True)
            page.wait_for_timeout(500)
            page.screenshot(path=str(output / "node-offline.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
