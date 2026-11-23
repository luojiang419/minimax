"""正式克隆页验证专业深度模式先规划、预览，再允许云端提交。"""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import os
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path.startswith("/clone-center/app.js"):
            script = (ROOT / "web/clone-center/app.js").read_text(encoding="utf-8")
            script += "\nwindow.__cloneTestState=state; window.__cloneTestUpdate=update;\n"
            data = script.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path != "/parent":
            return super().do_GET()
        html = b"""<!doctype html><meta charset="utf-8">
<iframe src="/clone-center/index.html" style="width:1280px;height:850px"></iframe>
<script>
window.submissions=[];
window.addEventListener('message', event => {
  if(event.data?.type==='clone-ready') event.source.postMessage(
    {type:'cloud-h3-state',engine:'compshare_h3',referenceType:'depth',jobs:[]},'*');
  if(event.data?.type==='clone-cloud-submit') {
    window.submissions.push(event.data.request);
    event.source.postMessage({type:'clone-cloud-submit-result',nonce:event.data.nonce,taskId:'mock-task'},'*');
  }
});
</script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)


def test_depth_plan_requires_user_review_before_cloud_submit():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            plans = []

            def clone_api(route):
                url = route.request.url
                if url.endswith("/config"):
                    route.fulfill(json={"resolutions": ["0.2MP 16:9 - 608x352"],
                        "settings": {"depth_mode": "portrait", "depth_model": "small", "resolution": "0.2MP 16:9 - 608x352", "upscale": False, "steps": 12, "seed": ""},
                        "models": {}, "depth_models": []})
                elif url.endswith("/cloud-plan"):
                    body = route.request.post_data_json
                    plans.append(body)
                    route.fulfill(json={"schema": "clone.cloud-depth/v2", "reference_type": "depth",
                        "depth_id": body["depth_id"], "background_image_id": body["background_image_id"],
                        "scene_text": body["scene_text"], "source_prompt": "",
                        "supplement": body.get("supplement"),
                        "people_image_ids": ["person-image"],
                        "bindings": [{"tag": "<Picture 1>", "role": "人物 1：身份与服装"},
                            {"tag": "<Picture 2>", "role": "背景场景图"},
                            {"tag": "<Video 1>", "role": "深度视频"}], "prompt": "Qwen checked prompt",
                        "qwen_context": {"prompt_tokens": 880, "completion_tokens": 183,
                                         "total_tokens": 1063, "limit": 4096, "attempted_limits": [4096]}})
                elif url.endswith("/prompt"):
                    route.fulfill(json={"prompt": "Auto clone prompt"})
                elif url.endswith("/assets") and route.request.method == "POST":
                    route.fulfill(json={"id": "background", "name": "background.png",
                                        "url": "/api/clone/assets/background/media"})
                elif url.endswith("/tasks"):
                    route.fulfill(json={"items": [], "paused": False})
                else:
                    route.fulfill(json={})

            page.route("**/api/clone/**", clone_api)
            page.goto(f"http://127.0.0.1:{server.server_port}/parent")
            frame = page.frame_locator("iframe")
            frame.locator("#referenceMode").select_option("extracted_depth")
            frame.locator("#parametersToggle").click()
            frame.locator("#cloudResolution").select_option("2K")
            frame.locator("#cloudRatio").select_option("3:4")
            frame.locator("#cloudDuration").fill("7")
            frame.locator("#parametersToggle").click()
            frame.locator("#cloudSceneOpen").click()
            frame.locator("#cloudDepthOptions").wait_for(state="visible")
            frame.locator("#sceneText").fill("场景图A是雨夜街道")
            frame.locator("#backgroundImageUpload").wait_for()
            frame.locator("#backgroundImageFile").set_input_files({
                "name": "background.png", "mimeType": "image/png", "buffer": b"mock image"})
            frame.locator("#backgroundImageDetails").wait_for(state="visible")
            assert "background.png" in frame.locator("#backgroundImageName").inner_text()
            frame.locator("#cloudSceneClose").click()
            frame.locator("#supplement-editor").fill("女主角穿红色外套")
            frame.locator("#generate").evaluate("""button => {
              Object.assign(window.__cloneTestState, {sourceId:'source',depthId:'depth',depth:true,
                mode:'single',duration:8,start:0,end:8,
                people:[{position:'中间',images:[{id:'person-image'}]}]});
              window.__cloneTestUpdate();
            }""")
            frame.locator("#generate").click()
            frame.locator("#cloudPlanDialog").wait_for(state="visible")
            assert plans and plans[0]["background_image_id"] == "background"
            assert plans[0]["supplement"]["text"] == "女主角穿红色外套"
            assert (plans[0]["cloud_resolution"], plans[0]["cloud_ratio"], plans[0]["output_duration"]) == ("2K", "3:4", 7)
            assert page.evaluate("window.submissions.length") == 0
            assert "<Video 1>" in frame.locator("#cloudPlanBindings").inner_text()
            assert "<Video 2>" not in frame.locator("#cloudPlanBindings").inner_text()
            assert "1063 / 4096" in frame.locator("#cloudPlanContext").inner_text()
            assert frame.locator("#cloudPlanPrompt").count() == 0
            assert plans[0].get("manual_prompt") is False
            preview = ROOT / ".tmp/cloud-depth-preview.png"
            preview.parent.mkdir(exist_ok=True)
            page.screenshot(path=str(preview), full_page=True)
            frame.locator("#cloudPlanConfirm").click()
            page.wait_for_function("window.submissions.length===1")
            assert page.evaluate("window.submissions[0].cloud_plan.prompt") == "Qwen checked prompt"
            assert page.evaluate("[window.submissions[0].cloud_resolution, window.submissions[0].cloud_ratio, window.submissions[0].output_duration]") == ["2K", "3:4", 7]
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()


def test_asset_images_drop_on_whole_person_panel_and_background_area():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            errors = []
            uploads = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def clone_api(route):
                url = route.request.url
                if url.endswith("/config"):
                    route.fulfill(json={"resolutions": [], "settings": {}, "models": {}, "depth_models": []})
                elif url.endswith("/assets") and route.request.method == "POST":
                    asset_id = f"image-{len(uploads) + 1}"
                    uploads.append(asset_id)
                    route.fulfill(json={"id": asset_id, "name": asset_id,
                                        "url": f"/api/clone/assets/{asset_id}/media"})
                elif url.endswith("/tasks"):
                    route.fulfill(json={"items": [], "paused": False})
                else:
                    route.fulfill(json={})

            page.route("**/api/clone/**", clone_api)
            page.goto(f"http://127.0.0.1:{server.server_port}/parent")
            frame = page.frame_locator("iframe")
            frame.locator("#referenceMode").select_option("extracted_depth")
            frame.locator("#personCount").evaluate("""select => {
              select.value = '2';
              select.dispatchEvent(new Event('change', {bubbles:true}));
            }""")
            assert frame.locator(".slot").count() == 2
            frame.locator("#activePerson").select_option("1")
            frame.locator(".slot").nth(1).locator(".slotheader").evaluate("""target => {
              const data = new DataTransfer();
              data.items.add(new File(['front'], 'front.png', {type:'image/png'}));
              data.items.add(new File(['side'], 'side.jpg', {type:'image/jpeg'}));
              target.dispatchEvent(new DragEvent('dragover', {bubbles:true,cancelable:true,dataTransfer:data}));
              target.dispatchEvent(new DragEvent('drop', {bubbles:true,cancelable:true,dataTransfer:data}));
            }""")
            page.wait_for_function("""() => document.querySelector('iframe').contentWindow
              .__cloneTestState.people[1].images.every(image => image.id)
              && document.querySelector('iframe').contentWindow.__cloneTestState.people[1].images.length === 2""")
            assert frame.locator(".slot").nth(0).locator(".thumb").count() == 0
            assert frame.locator(".slot").nth(1).locator(".thumb").count() == 2
            frame.locator("#cloudSceneOpen").click()
            frame.locator("#cloudDepthOptions > p").first.evaluate("""target => {
              const data = new DataTransfer();
              data.items.add(new File(['room'], 'room.webp', {type:'image/webp'}));
              target.dispatchEvent(new DragEvent('dragover', {bubbles:true,cancelable:true,dataTransfer:data}));
              target.dispatchEvent(new DragEvent('drop', {bubbles:true,cancelable:true,dataTransfer:data}));
            }""")
            frame.locator("#backgroundImageDetails").wait_for(state="visible")
            assert len(uploads) == 3
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()


def test_depth_adjust_dialog_and_fixed_settings_button():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1300, "height": 620})
            page.route("**/api/clone/**", lambda route: route.fulfill(json={
                "items": [], "paused": False, "resolutions": [], "settings": {},
                "models": {}, "depth_models": [],
            }))
            page.goto(f"http://127.0.0.1:{server.server_port}/parent")
            page.locator("iframe").evaluate("frame => frame.style.height = '500px'")
            frame = page.frame_locator("iframe")
            frame.locator("#referenceMode").select_option("extracted_depth")
            frame.locator("#extract").evaluate("""button => {
              Object.assign(window.__cloneTestState, {sourceId:'source',depthId:'depth',depth:true,
                mode:'single',duration:8,start:0,end:8,
                jobs:[{id:'depth',kind:'depth',status:'done',request:{controls:{contrast:135}}}],
                people:[{position:'中间',images:[{id:'person-image'}]}]});
              window.__cloneTestUpdate();
            }""")
            assert frame.locator("#extract").inner_text() == "重新提取"
            assert frame.locator("#depthAdjustOpen").is_visible()
            before = frame.locator("#settingsOpen").bounding_box()["y"]
            scrolled = frame.locator(".guide-scroll").evaluate("panel => { panel.scrollTop = 160; return panel.scrollTop; }")
            assert scrolled > 0
            assert abs(frame.locator("#settingsOpen").bounding_box()["y"] - before) < 1
            frame.locator("#depthAdjustOpen").click()
            assert frame.locator("#depthAdjustDialog").is_visible()
            assert frame.locator('[data-depth-control="contrast"]').input_value() == "135"
            apply_box = frame.locator("#depthAdjustApply").bounding_box()
            iframe_box = page.locator("iframe").bounding_box()
            assert apply_box["y"] + apply_box["height"] <= iframe_box["y"] + iframe_box["height"]
            if os.getenv("CLONE_DEPTH_ADJUST_SCREENSHOT"):
                page.screenshot(path=os.environ["CLONE_DEPTH_ADJUST_SCREENSHOT"])
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_depth_plan_requires_user_review_before_cloud_submit()
    test_asset_images_drop_on_whole_person_panel_and_background_area()
