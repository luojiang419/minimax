"""Verify that the desktop dock stays in charge across local and platform modes.

Run with: python tests/test_unified_dock_browser.py
Requires Playwright and the installed Microsoft Edge browser.
"""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "desktop-workbench/src"), **kwargs)

    def log_message(self, *_args):
        pass


BRIDGE = """
localStorage.setItem('minimax-platform-auto-login', 'true');
window.__settings = {
  generation_engine: 'local', acceleration_mode: 'sage_attention', default_steps: 12,
  vram_reserve_gb: 2, nsfw_profile: 'standard', preflight_enabled: true,
  free_gpu_cache_after_task: false, nsfw_enabled: false
};
window.__TAURI__ = {
  core: { invoke: async (name, args = {}) => {
    if (name === 'get_panel_settings') return window.__settings;
    if (name === 'set_generation_engine')
      return window.__settings = {...window.__settings, generation_engine: args.engine};
    if (name === 'service_status') return {running: false};
    if (name === 'api_status') return {ready: false};
    if (name === 'system_resources') return {memory: {used_gb: 0, total_gb: 32}, gpu: []};
    if (name === 'platform_service_config') return {base_url: 'https://platform.test'};
    if (name === 'platform_load_refresh_token') return 'saved';
    if (name === 'platform_load_login') return null;
    if (name === 'platform_http') return {status: 200, body: ({
      '/auth/refresh': {access_token: 'access', refresh_token: 'saved'},
      '/me': {id: 'u', name: 'user', email: 'u@example.com', role: 'user'},
      '/wallet': {available: 50, reserved: 0},
      '/recharge-orders': [], '/jobs': [], '/support/tickets': [],
      '/health': {upstream_mode: 'real', payment_ready: true},
      '/pricing': {max_recharge_yuan: 1000, points_per_yuan: 50, recharge_packages: []}
    })[args.path] || {}};
    return {};
  }},
  event: {listen: async () => () => {}}
};
"""


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            context.add_init_script(BRIDGE)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            dock = page.locator(".app .dock")
            assert dock.is_visible()
            initial_box = dock.bounding_box()
            page.locator('.platform-run-switch [data-run-mode="cloud"]').click()
            cloud = page.frame_locator(".platform-shell")
            cloud.get_by_role("heading", name="云端概览").wait_for()
            assert dock.is_visible()
            cloud_box = dock.bounding_box()
            assert all(abs(cloud_box[key] - initial_box[key]) <= 1 for key in initial_box), (initial_box, cloud_box)
            assert not cloud.locator("#dock").is_visible()
            assert cloud.locator("#dock button").count() == 0
            frame_box = page.locator('.platform-shell').bounding_box()
            assert abs(frame_box['y'] + frame_box['height'] - cloud_box['y']) <= 1, (frame_box, cloud_box)
            assert dock.locator("button.active").get_attribute("data-target") == "overview"
            page.locator('.app .dock [data-target="settings"]').click()
            cloud.get_by_role("heading", name="云端设置").wait_for()
            assert dock.locator("button.active").get_attribute("data-target") == "settings"
            page.locator('.app .dock [data-target="overview"]').click()
            cloud.get_by_role("heading", name="云端概览").wait_for()
            for target in ("workbench", "clone", "works"):
                dock.locator(f'[data-target="{target}"]').click()
                assert page.locator(f'[data-page="{target}"].page.active').count() == 1
                assert dock.is_visible()
            page.locator('.app .dock [data-target="overview"]').click()
            cloud.get_by_role("heading", name="云端概览").wait_for()
            page.locator('.platform-run-switch [data-run-mode="local"]').click()
            page.locator('.platform-shell').wait_for(state="hidden")
            assert dock.is_visible()
            local_box = dock.bounding_box()
            assert all(abs(local_box[key] - initial_box[key]) <= 1 for key in initial_box)
            assert not errors, errors
            restored = browser.new_context(viewport={"width": 1280, "height": 800})
            restored.add_init_script("localStorage.setItem('minimax-page', 'settings');" + BRIDGE.replace(
                "generation_engine: 'local'", "generation_engine: 'platform_h3'"
            ))
            restored_page = restored.new_page()
            restored_page.goto(f"http://127.0.0.1:{server.server_port}/")
            restored_page.frame_locator(".platform-shell").get_by_role(
                "heading", name="云端设置"
            ).wait_for()
            assert restored_page.locator(".app .dock").is_visible()
            assert restored_page.locator(".app .dock button.active").get_attribute("data-target") == "settings", restored_page.evaluate("""() => ({active:document.querySelector('.app .dock button.active')?.dataset.target,page:document.querySelector('.page.active')?.dataset.page,stored:localStorage.getItem('minimax-page')})""")
            assert restored_page.frame_locator(".platform-shell").locator("#dock button").count() == 0
            for engine, node_setup in (
                ("compshare_h3", ""),
                ("local", "localStorage.setItem('minimax-compute-node-v1','127.0.0.1:7890');"
                 "localStorage.setItem('minimax-compute-node-enabled-v1','true');"),
            ):
                other = browser.new_context(viewport={"width": 1280, "height": 800})
                other.add_init_script(node_setup + BRIDGE.replace(
                    "generation_engine: 'local'", f"generation_engine: '{engine}'"
                ))
                other_page = other.new_page()
                other_page.goto(f"http://127.0.0.1:{server.server_port}/")
                assert other_page.locator(".app .dock").is_visible()
                assert other_page.locator(".app .dock button[data-target]").count() == 6
                assert other_page.locator(".platform-shell").is_hidden()
                other.close()
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
