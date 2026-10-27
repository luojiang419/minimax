"""节点任务阶段与百分比→完成播放→后台保存；不提交付费生成。"""

import json
import mimetypes
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_cloud_h3_browser import BRIDGE

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://tauri.localhost"
NODE = "https://preview-node.example:8443"


@pytest.mark.parametrize("held", ["download", "persistence"])
def test_node_preview_follows_stages_and_plays_before_save_completes(held):
    now = time.time()
    stale = {
        "id": "preview-task",
        "status": "running",
        "message": "旧缓存",
        "created_at": now - 200,
        "updated_at": now - 100,
        "steps": 8,
        "duration": 15,
        "resolution": "0.6MP 9:16 - 608x1056",
        "mode": "keyframes",
    }
    row = {
        **stale,
        "archiveKey": NODE + "|video|preview-task",
        "sourceBase": NODE,
        "remoteNode": True,
        "kind": "video",
        "output": "",
    }
    native = {"remoteTasks": [row], "nodeSources": [{"id": NODE, "since": now - 300}]}
    extra = f"""<script>
      const original=__TAURI__.core.invoke;window.saveCalls=0;window.paidSubmissions=0;window.persistWaiters=[];window.downloadWaiters=[];
      const native={json.dumps(native)};
      __TAURI__.core.convertFileSrc=()=>location.origin+'/fixture-local.mp4';
      __TAURI__.core.invoke=async(name,args={{}})=>{{
        if(name==='get_panel_settings')return {{generation_engine:'local',compute_node_enabled:true,compute_node_address:'{NODE}',acceleration_mode:'sage_attention',default_steps:8}};
        if(name==='get_assistant_settings')return {{enabled:false}};
        if(name==='restore_workbench_state')return native;
        if(name==='upsert_workbench_task'){{
          if(args.task.status==='done'&&'{held}'==='persistence')return new Promise(resolve=>persistWaiters.push(()=>resolve(args.task)));
          return args.task;
        }}
        if(name==='archive_node_work'){{saveCalls++;const result={{...args.task,localPath:'C:/internal/node.mp4',downloadPath:'D:/downloads/node.mp4',filename:'node.mp4'}};
          if('{held}'==='download')return new Promise(resolve=>downloadWaiters.push(()=>resolve(result)));return result;
        }}
        return original(name,args);
      }};</script>"""
    state = {"phase": "sample", "details": 0, "submissions": 0}
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(
            "localStorage.setItem('minimax-page','workbench');localStorage.setItem('minimax-current-job','preview-task');"
        )

        def static(route):
            path = urlsplit(route.request.url).path.lstrip("/") or "index.html"
            file = ROOT / "desktop-workbench/src" / path
            if path == "fixture-local.mp4":
                return route.fulfill(
                    body=(
                        ROOT / "prototypes/clone-center/assets/sample.mp4"
                    ).read_bytes(),
                    content_type="video/mp4",
                )
            if not file.is_file():
                return route.fulfill(status=404, body="not found")
            data = file.read_bytes()
            if path == "index.html":
                data = (
                    data.decode()
                    .replace("<head>", "<head>" + BRIDGE + extra, 1)
                    .encode()
                )
            route.fulfill(
                body=data,
                content_type=mimetypes.guess_type(str(file))[0]
                or "application/octet-stream",
            )

        def node(route):
            path = urlsplit(route.request.url).path
            headers = {"Access-Control-Allow-Origin": ORIGIN}
            if route.request.method == "POST":
                state["submissions"] += 1
                return route.fulfill(
                    status=500,
                    json={"detail": "no generation allowed"},
                    headers=headers,
                )
            if path == "/api/node-info":
                data = {"api": "minimax-compute-node", "version": 1}
            elif path == "/api/config":
                data = {
                    "resolutions": [stale["resolution"]],
                    "defaults": {
                        "resolution": stale["resolution"],
                        "duration": 15,
                        "steps": 8,
                    },
                    "acceleration_mode": "sage_attention",
                }
            elif path == "/api/status":
                data = {"ready": True, "h3_nodes": {"ok": True}, "queue": {}}
            elif path == "/api/resources":
                data = {}
            elif path == "/api/job-history":
                data = {"items": [stale]}
            elif path == "/api/jobs/preview-task":
                state["details"] += 1
                phase = state["phase"]
                done = phase == "done"
                data = {
                    **stale,
                    "updated_at": now,
                    "status": "done" if done else "running",
                    "message": "生成完成" if done else "H3当前阶段 7/8",
                    "model_preparation": None,
                    "progress": 100 if done else 88,
                    "started_at": now - 107,
                    "sampling_timing": {
                        "stage": "save" if done else phase,
                        "completed_steps": 8 if phase != "sample" else 7,
                        "total_steps": 8,
                        "estimated_completion_at": now + 50,
                    },
                    "output": "/outputs/complete.mp4" if done else "",
                }
            elif path == "/outputs/complete.mp4":
                return route.fulfill(
                    body=(
                        ROOT / "prototypes/clone-center/assets/sample.mp4"
                    ).read_bytes(),
                    content_type="video/mp4",
                    headers=headers,
                )
            else:
                data = {"items": [], "jobs": [], "images": [], "total": 0}
            route.fulfill(json=data, headers=headers)

        page.route(ORIGIN + "/**", static)
        page.route(NODE + "/**", node)
        page.goto(ORIGIN, wait_until="domcontentloaded")
        expect(page.locator(".preview-sampling-label")).to_have_text(
            "88%", timeout=12000
        )
        expect(page.locator("[data-eta-stage]").first).to_have_text("当前阶段 7/8")
        expect(
            page.locator('.preview-generation-stages [data-pipeline-step="2"]')
        ).to_have_attribute("aria-current", "step")
        output = ROOT / "outputs/node-preview231"
        output.mkdir(exist_ok=True)
        page.locator(".preview").screenshot(path=str(output / f"{held}-sample-88.png"))
        state["phase"] = "decode"
        expect(page.locator("[data-eta-stage]").first).to_have_text(
            "当前阶段 · 解码音画", timeout=8000
        )
        state["phase"] = "save"
        expect(page.locator("[data-eta-stage]").first).to_have_text(
            "当前阶段 · 合成保存", timeout=8000
        )
        state["phase"] = "done"
        expect(page.locator(".preview-media")).to_be_visible(timeout=8000)
        expect(page.locator(".preview-copy")).to_be_hidden()
        expect(page.locator(".preview")).not_to_have_class("is-loading")
        page.wait_for_function('document.querySelector(".preview-media").readyState>=2')
        # 视频已能播放，然后才允许持久化/下载完成。
        page.evaluate("persistWaiters.forEach(f=>f());downloadWaiters.forEach(f=>f())")
        page.wait_for_function(
            "JSON.parse(localStorage.getItem('minimax-remote-node-tasks-v1')).some(r=>r.downloadPath==='D:/downloads/node.mp4')"
        )
        expect(page.locator(".task-list")).to_contain_text("已自动保存本机")
        assert state["details"] >= 4 and state["submissions"] == 0
        assert not errors, errors
        page.locator(".preview").screenshot(path=str(output / f"{held}-completed.png"))
        browser.close()
