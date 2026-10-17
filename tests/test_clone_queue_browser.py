"""用正式克隆页验证本地和云端任务按创建时间混排。"""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import os
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import expect, sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path == "/parent-compare":
            html = """<!doctype html><meta charset="utf-8">
<iframe src="/clone-center/index.html" style="width:1280px;height:850px"></iframe>
<script>
window.addEventListener('message', event => {
  if (event.data?.type === 'clone-export-compare') {
    window.exportRequest = event.data;
    event.source.postMessage({type:'clone-export-compare-result',nonce:event.data.nonce,result:{saved:true,path:'C:/exports/compare.mp4'}}, '*');
    return;
  }
  if (event.data?.type !== 'clone-ready') return;
  event.source.postMessage({type:'cloud-h3-state',engine:'compshare_h3',jobs:[{
    id:'compare-task',kind:'generate',cloud:true,created_at:1790181293,status:'done',percent:100,
    resolution:'480P',duration:5,
    request:{source_name:'帐篷参考片.mp4',depth_id:'depth-compare',people:[{}],supplement:{text:'替换人物'},reference_summary:['same_person_multiview']},
    result:{video:'/clone-center/assets/test-video.mp4'}
  }]}, '*');
});
</script>""".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return
        if self.path == "/parent-progress":
            html = """<!doctype html><meta charset="utf-8">
<iframe src="/clone-center/index.html" style="width:1280px;height:850px"></iframe>
<script>
window.cloudJob = {id:'cloud-progress',kind:'generate',cloud:true,
  created_at:Math.floor(Date.now()/1000)-125,status:'queued',percent:0,
  resolution:'480P',ratio:'16:9',duration:5,message:'预计剩余 60 秒',
  request:{source_name:'参考视频.mp4',people:[{}]}};
window.sendCloudJob = () => document.querySelector('iframe').contentWindow.postMessage(
  {type:'cloud-h3-state',engine:'compshare_h3',jobs:[window.cloudJob]}, '*');
window.addEventListener('message', event => { if (event.data?.type === 'clone-ready') sendCloudJob(); });
</script>""".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return
        if self.path == "/parent":
            html = """<!doctype html><meta charset="utf-8">
<iframe src="/clone-center/index.html" style="width:1280px;height:850px"></iframe>
<script>
window.addEventListener('message', event => {
  if (event.data?.type !== 'clone-ready') return;
  event.source.postMessage({type:'cloud-h3-state',engine:'compshare_h3',jobs:[{
    id:'01a0cf1e-bd94-7066-9d48-35943f2448ff',kind:'generate',cloud:true,
    created_at:1790181293,status:'done',percent:100,
    resolution:'2K',ratio:'3:4',duration:7,
    request:{source_name:'案例视频2.mp4',resolution:'2K',people:[{}],upscale:true},
    result:{video:'https://example.com/clone.mp4'}
  }]}, '*');
});
</script>""".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
        else:
            super().do_GET()


def test_recent_cloud_clone_is_first():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1300, "height": 900})

            def clone_api(route):
                if "/config" in route.request.url:
                    route.fulfill(json={
                        "resolutions": ["0.2MP 16:9 - 608x352"],
                        "settings": {"depth_mode": "portrait", "depth_model": "small",
                                     "resolution": "0.2MP 16:9 - 608x352", "upscale": False,
                                     "steps": 12, "seed": ""},
                        "models": {}, "depth_models": [],
                    })
                else:
                    route.fulfill(json={"items": [{
                        "id": f"local-{index:02d}", "kind": "generate", "status": "done",
                        "created_at": 1790132952 - index,
                        "request": {"source_name": f"本地源片{index}", "people": [{}]},
                    } for index in range(21)], "paused": False})

            page.route("**/api/clone/**", clone_api)
            page.goto(f"http://127.0.0.1:{server.server_port}/parent")
            frame = page.frame_locator("iframe")
            frame.locator("#queue .job").first.wait_for()
            page.wait_for_function("document.querySelector('iframe')?.contentDocument?.querySelector('#queueCount')?.textContent === '22'")
            assert frame.locator("#queueCount").inner_text() == "22"
            first_card = frame.locator("#queue .job").first
            assert first_card.locator(".job-title").inner_text() == "复刻 01a0cf"
            assert first_card.locator(".job-meta").inner_text().startswith("完成 · 优云智算 H3 · 2K · 7秒")
            assert first_card.locator(".job-thumbnail").bounding_box()["width"] == 46
            assert first_card.locator(".job-thumbnail").bounding_box()["height"] == 46
            assert first_card.locator(".job-menu-trigger").evaluate(
                "button => getComputedStyle(button).borderTopWidth"
            ) == "1px"
            assert first_card.locator(".job-variants").is_visible()
            assert frame.locator("#queuePanel").is_visible()
            assert frame.locator("#parametersToggle").is_enabled()
            frame.locator("#parametersToggle").click()
            assert frame.locator("#cloudResolution").is_visible()
            assert frame.locator("#cloudRatio").is_visible()
            assert frame.locator("#cloudDuration").is_visible()
            assert frame.locator("#resolution").is_hidden()
            browser.close()
    finally:
        server.shutdown()


def test_cloud_progress_card_opens_elapsed_animation():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            page.route("**/api/clone/**", lambda route: route.fulfill(json={"items": [], "paused": False}))
            page.goto(f"http://127.0.0.1:{server.server_port}/parent-progress")
            frame = page.frame_locator("iframe")
            card = frame.locator("#queue .job").first
            card.wait_for()
            assert "can-preview" in card.get_attribute("class")
            card.click()
            frame.locator(".processing.cloud-active").wait_for(state="visible")
            assert "已用 2 分" in frame.locator("#progressDetail").inner_text()
            page.evaluate("window.cloudJob.status='done'; window.cloudJob.result={video:'https://example.com/clone.mp4'}; window.sendCloudJob()")
            frame.locator("#resultVideo").wait_for(state="visible")
            expect(frame.locator(".processing")).to_be_hidden()
            browser.close()
    finally:
        server.shutdown()


def test_finished_card_opens_split_and_wipe_comparison():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            video = (ROOT / "tests/fixtures/mock-upstream-video.mp4").read_bytes()
            def route_clone(request):
                if request.request.url.endswith("/source"):
                    request.fulfill(body=video, content_type="video/mp4")
                elif "/config" in request.request.url:
                    request.fulfill(json={"resolutions": ["0.2MP 16:9 - 608x352"], "settings": {"depth_mode": "portrait", "depth_model": "small", "upscale": False, "steps": 12, "seed": ""}, "models": {}, "depth_models": []})
                else:
                    request.fulfill(json={"items": [], "paused": False})
            page.route("**/api/clone/**", route_clone)
            page.route("**/clone-center/assets/test-video.mp4", lambda route: route.fulfill(body=video, content_type="video/mp4"))
            page.goto(f"http://127.0.0.1:{server.server_port}/parent-compare")
            frame = page.frame_locator("iframe")
            card = frame.locator("#queue .job").first
            card.wait_for()
            assert "本次补充需求" not in card.inner_text()
            assert "已识别" not in card.inner_text()
            assert "原分辨率" not in card.inner_text()
            assert "帐篷参考片.mp4" not in card.inner_text()
            assert card.get_by_role("button", name="生成 2× 超分").is_visible()
            if os.getenv("CLONE_CARD_SCREENSHOT"):
                page.screenshot(path=os.environ["CLONE_CARD_SCREENSHOT"])
            card.dblclick(position={"x": 72, "y": 10})
            dialog = frame.locator("#videoCompareDialog")
            dialog.wait_for(state="visible")
            if os.getenv("CLONE_COMPARE_SCREENSHOT"):
                page.screenshot(path=os.environ["CLONE_COMPARE_SCREENSHOT"])
            assert frame.locator("#videoCompareSource").get_attribute("src").endswith("/api/clone/tasks/depth-compare/source")
            assert frame.locator("#videoCompareResult").get_attribute("src") == "/clone-center/assets/test-video.mp4"
            dialog.get_by_role("button", name="播放", exact=True).click()
            page.wait_for_function("[...document.querySelector('iframe').contentDocument.querySelectorAll('#videoCompareStage video')].every(video => video.readyState > 1 && !video.paused)")
            dialog.get_by_role("button", name="暂停", exact=True).click()
            dialog.get_by_role("button", name="划像对比").click()
            assert "wipe" in frame.locator("#videoCompareStage").get_attribute("class")
            frame.locator("#videoCompareWipe").fill("70")
            assert frame.locator("#videoCompareStage").evaluate("node => node.style.getPropertyValue('--compare-split')") == "70%"
            dialog.get_by_role("button", name="导出对比视频").click()
            page.wait_for_function("window.exportRequest?.taskId === 'compare-task'")
            assert page.evaluate("window.exportRequest.cloud") is True
            dialog.get_by_role("button", name="双屏联动").click()
            assert "wipe" not in frame.locator("#videoCompareStage").get_attribute("class")
            labels = frame.locator(".video-compare-pane span").evaluate_all("nodes => nodes.map(node => { const r = node.getBoundingClientRect(); return {left:r.left,right:r.right}; })")
            divider = frame.locator(".video-compare-pane.source").evaluate("node => node.getBoundingClientRect().right")
            assert abs(divider - labels[0]["right"] - (labels[1]["left"] - divider)) < 2
            stage = frame.locator("#videoCompareStage")
            box = stage.bounding_box()
            page.mouse.move(box["x"] + box["width"] / 4, box["y"] + box["height"] / 2)
            page.mouse.wheel(0, -200)
            transforms = frame.locator("#videoCompareStage video").evaluate_all("nodes => nodes.map(node => node.style.transform)")
            assert all("scale(1.15)" in value for value in transforms)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] / 4 + 35, box["y"] + box["height"] / 2 + 20)
            page.mouse.up()
            moved = frame.locator("#videoCompareStage video").evaluate_all("nodes => nodes.map(node => node.style.transform)")
            assert moved[0] == moved[1] and moved[0] != transforms[0]
            frame.locator("#videoCompareResult").evaluate("video => { video.currentTime = 0; video.playbackRate = 0.25; }")
            dialog.get_by_role("button", name="播放", exact=True).focus()
            page.keyboard.press("Space")
            page.wait_for_function("!document.querySelector('iframe').contentDocument.querySelector('#videoCompareResult').paused")
            page.keyboard.press("Space")
            page.wait_for_function("document.querySelector('iframe').contentDocument.querySelector('#videoCompareResult').paused")
            dialog.get_by_role("button", name="关闭视频对比").click()
            expect(dialog).to_be_hidden()
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_recent_cloud_clone_is_first()
    test_cloud_progress_card_opens_elapsed_animation()
