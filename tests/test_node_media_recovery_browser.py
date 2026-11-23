"""节点换址后的同ID历史不能泄漏播放器；损坏本地入口可回退原节点。"""

import json
import mimetypes
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_cloud_h3_browser import BRIDGE

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://tauri.localhost"
OLD = "https://old-node.example:8443"
NODE = "https://new-node.example:8443"


@pytest.mark.parametrize(("local_ok", "fallback_ok"), [(True, True), (False, True), (False, False)])
def test_readdressed_node_keeps_bounded_players_and_source_selection(local_ok, fallback_ok):
    now = time.time()
    done = {
        "id": "same-task", "status": "done", "output": "/outputs/result.mp4",
        "output_available": True, "created_at": now - 1000,
        "duration": 2, "steps": 8, "resolution": "0.2MP 16:9 - 608x352",
    }
    archived = {
        **done, "archiveKey": OLD + "|video|same-task", "sourceBase": OLD,
        "remoteNode": True, "kind": "video", "localPath": "C:/saved/result.mp4",
        "filename": "result.mp4", "downloadPath": "C:/saved/result.mp4",
        "externalUrl": OLD + done["output"],
    }
    native = {"remoteTasks": [archived], "nodeSources": [{"id": NODE, "since": now}]}
    extra = f"""<script>
    const original=__TAURI__.core.invoke;
    __TAURI__.core.convertFileSrc=()=>location.origin+'/native.mp4';
    __TAURI__.core.invoke=async(name,args={{}})=>{{
      if(name==='get_panel_settings')return {{generation_engine:'local',compute_node_enabled:true,compute_node_address:'{NODE}',acceleration_mode:'sage_attention',default_steps:8}};
      if(name==='get_assistant_settings')return {{enabled:false}};
      if(name==='restore_workbench_state')return {json.dumps(native)};
      if(name==='upsert_workbench_task')return args.task;
      return original(name,args);
    }};
    window.detachedVideos=[];
    new MutationObserver(records=>records.forEach(r=>r.removedNodes.forEach(n=>{{
      if(n.nodeType===1)n.querySelectorAll('video').forEach(v=>detachedVideos.push(v));
    }}))).observe(document.documentElement,{{subtree:true,childList:true}});
    </script>"""
    state = {"reads": 0, "posts": 0, "old_media": 0}
    errors = []
    sample = (ROOT / "prototypes/clone-center/assets/sample.mp4").read_bytes()
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('minimax-page','workbench')")

        def static(route):
            path = urlsplit(route.request.url).path.lstrip("/") or "index.html"
            if path == "native.mp4":
                return route.fulfill(
                    status=200 if local_ok else 404,
                    body=sample if local_ok else b"missing", content_type="video/mp4",
                )
            file = ROOT / "desktop-workbench/src" / path
            if not file.is_file():
                return route.fulfill(status=404, body="not found")
            data = file.read_bytes()
            if path == "index.html":
                data = data.decode().replace("<head>", "<head>" + BRIDGE + extra, 1).encode()
            route.fulfill(body=data, content_type=mimetypes.guess_type(str(file))[0] or "application/octet-stream")

        def node(route):
            url = urlsplit(route.request.url)
            headers = {"Access-Control-Allow-Origin": ORIGIN}
            if route.request.method != "GET":
                state["posts"] += 1
                return route.fulfill(status=500, body="no submissions")
            if url.path == "/outputs/result.mp4":
                if url.netloc.startswith("old-"):
                    state["old_media"] += 1
                    if not fallback_ok:
                        return route.fulfill(status=404, body="offline", headers=headers)
                return route.fulfill(body=sample, content_type="video/mp4", headers=headers)
            if url.path == "/api/node-info":
                data = {"api": "minimax-compute-node", "version": 1}
            elif url.path == "/api/config":
                data = {"resolutions": [done["resolution"]], "defaults": {"resolution": done["resolution"], "duration": 2, "steps": 8}, "acceleration_mode": "sage_attention"}
            elif url.path == "/api/status":
                data = {"ready": True, "h3_nodes": {"ok": True}, "queue": {}}
            elif url.path == "/api/jobs":
                state["reads"] += 1
                data = {"items": [{"id": "active", "status": "running", "message": f"stage-{state['reads']}", "created_at": now}]}
            elif url.path == "/api/job-history":
                data = {"items": [done]}
            else:
                data = {"items": [], "jobs": [], "images": [], "total": 0}
            route.fulfill(json=data, headers=headers)

        page.route(ORIGIN + "/**", static)
        page.route(NODE + "/**", node)
        page.route(OLD + "/**", node)
        page.goto(ORIGIN, wait_until="domcontentloaded")
        cards = page.locator('.task-list > .task-card')
        expect(cards).to_have_count(3)
        for _ in range(25):
            page.locator('.dock [data-target="overview"]').click()
            page.locator('.dock [data-target="workbench"]').click()
            expect(cards).to_have_count(3)
        assert page.locator('.task-list video').count() == 1
        assert page.evaluate("detachedVideos.filter(v=>!v.isConnected && v.hasAttribute('src')).length") == 0
        old = page.locator(f'.task-card[data-task-key="{archived["archiveKey"]}"]')
        current = page.locator(f'.task-card[data-task-key="{NODE}|video|same-task"]')
        old.click()
        media = page.locator('.preview-media')
        if local_ok or fallback_ok:
            expect(media).to_be_visible()
            page.wait_for_function("document.querySelector('.preview-media').readyState>=2")
            expect(media).to_have_attribute('src', ORIGIN + '/native.mp4' if local_ok else archived['externalUrl'])
            expect(page.locator('.task-card.selected')).to_have_count(1)
        else:
            expect(page.locator('.preview-title')).to_have_text('视频无法播放')
            expect(media).to_be_hidden()
        assert state['old_media'] == (0 if local_ok else 1)
        current.click()
        expect(media).to_have_attribute('src', NODE + done['output'])
        page.wait_for_function("document.querySelector('.preview-media').readyState>=2")
        # 错误页的高优先级样式不能把旧提示叠到新视频上。
        expect(page.locator('.preview')).not_to_have_class(re.compile(r'.*is-failed.*'))
        expect(page.locator('.preview-copy')).to_be_hidden()
        expect(page.locator('.preview-copy-error')).to_be_hidden()
        page.locator('.refresh-tasks').click()
        expect(media).to_have_attribute('src', NODE + done['output'])
        expect(page.locator('.task-card.selected')).to_have_count(1)
        assert state['old_media'] == (0 if local_ok else 1)
        assert not errors, errors
        assert state['posts'] == 0
        browser.close()
