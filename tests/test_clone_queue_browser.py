"""用正式克隆页验证本地和云端任务按创建时间混排。"""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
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

            page.route("http://127.0.0.1:7860/api/clone/**", clone_api)
            page.goto(f"http://127.0.0.1:{server.server_port}/parent")
            frame = page.frame_locator("iframe")
            frame.locator("#queue .job").first.wait_for()
            assert frame.locator("#queueCount").inner_text() == "22"
            assert frame.locator("#queue .job").first.locator("strong").first.inner_text() == "复刻 01a0cf"
            assert "2K · 3:4 · 7秒" in frame.locator("#queue .job").first.inner_text()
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
            page.route("http://127.0.0.1:7860/api/clone/**", lambda route: route.fulfill(json={"items": [], "paused": False}))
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
            assert frame.locator(".processing").is_hidden()
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_recent_cloud_clone_is_first()
    test_cloud_progress_card_opens_elapsed_animation()
