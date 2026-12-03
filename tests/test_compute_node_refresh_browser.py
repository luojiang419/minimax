"""节点刷新：慢本机IPC隔离、手工刷新、失败可见与自动恢复；不提交生成。"""

import mimetypes
from pathlib import Path
from urllib.parse import urlsplit
import pytest

from playwright.sync_api import expect, sync_playwright

from tests.test_cloud_h3_browser import BRIDGE

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://tauri.localhost"
NODE = "https://node.example:8443"


@pytest.mark.parametrize("entry", ["switch", "saved", "disk"])
def test_node_refresh_ignores_local_stall_and_recovers(entry):
    bridge = BRIDGE.replace(
        "window.__commands.push(command);",
        """window.__commands.push(command);
      if(command==='get_assistant_settings')return {enabled:false};
      if(command==='service_status')return new Promise(resolve=>{(window.__localStatusWaiters ||= []).push(resolve);});
      if(command==='service_endpoint' && window.__nodeEnabled && !window.__heldLocalEndpoint){
        window.__heldLocalEndpoint=true;return new Promise(resolve=>{(window.__localStatusWaiters ||= []).push(resolve);});
      }""",
    )
    bridge = bridge.replace(
        "if (command === 'set_generation_engine') window.__engine=args.engine;",
        "if (command === 'set_generation_engine') {window.__engine=args.engine;window.__nodeEnabled=Boolean(args.nodeEnabled);window.__nodeAddress=args.nodeAddress;}",
    )
    bridge = bridge.replace(
        "generation_engine:window.__engine,cloud_clone_reference_type",
        "generation_engine:window.__engine,compute_node_enabled:Boolean(window.__nodeEnabled),compute_node_address:window.__nodeAddress||'',cloud_clone_reference_type",
    )
    bridge = bridge.replace(
        "acceleration_mode:'standard',default_steps:12",
        "acceleration_mode:'sage_attention',default_steps:8",
    )
    if entry in ("saved", "disk"):
        bridge = bridge.replace(
            "window.__engine = 'local';",
            f"window.__engine = 'local';window.__nodeEnabled=true;window.__nodeAddress='{NODE}';",
        )
    state = {"reads": 0, "failure": False, "gpu": 12, "ready": True}
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        page.on("pageerror", lambda e: errors.append(str(e)))

        def static(route):
            relative = urlsplit(route.request.url).path.lstrip("/") or "index.html"
            path = (ROOT / "desktop-workbench/src" / relative).resolve()
            if (
                not path.is_relative_to(ROOT / "desktop-workbench/src")
                or not path.is_file()
            ):
                return route.fulfill(status=404, body="not found")
            content = path.read_bytes()
            if relative == "index.html":
                content = (
                    content.decode().replace("<head>", "<head>" + bridge, 1).encode()
                )
            route.fulfill(
                body=content,
                content_type=mimetypes.guess_type(str(path))[0]
                or "application/octet-stream",
            )

        def node(route):
            path = urlsplit(route.request.url).path
            headers = {"Access-Control-Allow-Origin": ORIGIN}
            if path == "/api/node-info":
                data = {"api": "minimax-compute-node", "version": 1}
            elif path == "/api/config":
                data = {
                    "resolutions": ["0.2MP 16:9 - 608x352"],
                    "defaults": {
                        "resolution": "0.2MP 16:9 - 608x352",
                        "duration": 2,
                        "steps": 8,
                    },
                    "acceleration_mode": "sage_attention",
                }
            elif path == "/api/status":
                state["reads"] += 1
                if state["failure"]:
                    return route.fulfill(
                        status=503,
                        json={"detail": "test node temporarily unavailable"},
                        headers=headers,
                    )
                data = {
                    "ready": state["ready"],
                    "h3_nodes": {"ok": True},
                    "queue": {},
                    "works_count": 3,
                }
            elif path == "/api/resources":
                data = {
                    "gpu": [{"memory_used_gb": state["gpu"], "memory_total_gb": 96}],
                    "memory": {"used_gb": 4, "total_gb": 64},
                }
            else:
                data = {"items": [], "total": 0, "jobs": []}
            route.fulfill(json=data, headers=headers)

        page.route(ORIGIN + "/**", static)
        page.route(NODE + "/**", node)
        if entry == "saved":
            page.add_init_script(
                f"localStorage.setItem('minimax-compute-node-v1','{NODE}');localStorage.setItem('minimax-compute-node-enabled-v1','true');localStorage.setItem('minimax-active-generation-engine','local');"
            )
        page.goto(ORIGIN)
        if entry == "switch":
            page.wait_for_function("window.__commands.includes('service_status')")
            page.locator(".dock [data-target=settings]").click()
            page.locator("[data-setting=generation]").click()
            page.locator(".performance-engine").select_option("node")
            page.locator(".compute-node-dialog-address").fill(NODE)
            page.locator(".compute-node-dialog-confirm").click()
        expect(page.locator(".hero-status strong")).to_have_text(
            "节点 H3 已就绪", timeout=10000
        )
        expect(page.locator(".settings-service-address")).to_have_text(NODE)
        expect(page.locator(".metric strong").first).to_have_text("12 / 96 GB")
        log_button = page.locator(".service-open-log")
        expect(log_button).to_be_enabled()
        if entry == "switch":
            log_button.click()
            page.wait_for_function("window.__commands.includes('open_service_log')")
        assert "start_service" not in page.evaluate("window.__commands")
        if entry == "saved":
            assert "service_status" not in page.evaluate("window.__commands")
        if entry in ("saved", "disk"):
            # 0.4.206 的 LAN/片场启动可异步查询本机端点。故意不返回，验证节点视图无需等待。
            assert page.evaluate("window.__localStatusWaiters?.length") > 0

        # 旧IPC在节点状态之后才返回，不能覆盖当前节点。
        page.evaluate(
            "window.__localStatusWaiters?.forEach(resolve=>resolve({running:false,web_url:'http://127.0.0.1:7860',message:'old local stopped'}))"
        )
        page.wait_for_timeout(200)
        expect(page.locator(".hero-status strong")).to_have_text("节点 H3 已就绪")
        state["gpu"] = 17
        before = state["reads"]
        page.locator(".refresh-service-status").click()
        expect(page.locator(".metric strong").first).to_have_text("17 / 96 GB")
        assert state["reads"] > before

        state["failure"] = True
        page.locator(".refresh-service-status").click()
        expect(page.locator(".hero-status strong")).to_have_text("节点状态读取失败")
        expect(page.locator(".hero-status p")).to_contain_text(
            "test node temporarily unavailable"
        )
        expect(page.locator(".metric strong").first).to_have_text("-")
        expect(page.locator(".settings-service-address")).to_have_text(NODE)
        # 不点按钮：后续自动轮询应恢复。
        state["failure"] = False
        state["gpu"] = 19
        expect(page.locator(".hero-status strong")).to_have_text(
            "节点 H3 已就绪", timeout=12000
        )
        expect(page.locator(".metric strong").first).to_have_text("19 / 96 GB")
        assert not errors, errors
        browser.close()
