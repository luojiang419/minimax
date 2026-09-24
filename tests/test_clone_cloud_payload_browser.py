"""正式工作台脚本验证深度/背景素材的云端引用顺序，无付费请求。"""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
from playwright.sync_api import sync_playwright

from tests.test_cloud_h3_browser import BRIDGE


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "desktop-workbench/src"), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path.startswith("/demo-runtime.js"):
            script = (ROOT / "desktop-workbench/src/demo-runtime.js").read_text(encoding="utf-8")
            script += "\nwindow.__cloneSubmit=submitCloneCloud; window.__cloneRuntime=runtime;\n"
            data = script.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path in ("/", "/index.html"):
            html = (ROOT / "desktop-workbench/src/index.html").read_text(encoding="utf-8")
            data = html.replace("<head>", "<head>" + BRIDGE, 1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()


def test_cloud_depth_payload_order_and_preflight():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 820})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def media(route):
                url = route.request.url
                if url.endswith("/media"):
                    kind = "image/jpeg"
                    data = b"person-image"
                elif url.endswith("/scene-frame"):
                    kind = "image/jpeg"
                    data = b"scene-image"
                else:
                    kind = "video/mp4"
                    data = b"reference-video"
                route.fulfill(status=200, body=data, content_type=kind,
                              headers={"Access-Control-Allow-Origin": "*"})

            page.route("http://127.0.0.1:7860/api/clone/**", media)
            page.goto(f"http://127.0.0.1:{server.server_port}")
            page.wait_for_function("typeof window.__cloneSubmit==='function'")
            request = {"depth_id": "depth", "background_video_id": "background",
                       "reference_type": "depth", "scene_text": "场景图A是雨夜街道",
                       "people": [{"images": ["person"]}], "prompt": "auto", "manual_prompt": False,
                       "duration": 8, "cloud_plan": {"schema": "clone.cloud-depth/v1",
                           "reference_type": "depth", "depth_id": "depth", "background_video_id": "background",
                           "people_image_ids": ["person"], "scene_text": "场景图A是雨夜街道",
                           "source_prompt": "", "scene_picture": True, "prompt": "Qwen scene plan"}}
            page.evaluate("window.__cloneRuntime.settings={generation_engine:'compshare_h3',cloud_clone_reference_type:'depth'}")
            page.evaluate("request => window.__cloneSubmit(request)", request)
            payload = page.evaluate("window.__submitted")
            assert [item["type"] for item in payload["content"]] == [
                "text", "image_url", "image_url", "video_url", "video_url"]
            assert [item.get("role") for item in payload["content"][1:]] == [
                "reference_image", "reference_image", "reference_video", "reference_video"]
            assert payload["content"][0]["text"].startswith("Qwen scene plan")
            assert payload["use_context_ir"] is True
            page.evaluate("window.__submitted=null")
            bad = {**request, "scene_text": "变更后的说明"}
            reason = page.evaluate("request => window.__cloneSubmit(request).then(()=>'',error=>String(error))", bad)
            assert "重新规划" in reason
            assert page.evaluate("window.__submitted") is None
            page.evaluate("window.__cloneRuntime.settings.cloud_clone_reference_type='source'")
            source_request = {"depth_id": "depth", "reference_type": "source",
                              "people": [{"images": ["person"]}], "prompt": "Original source prompt",
                              "duration": 8}
            page.evaluate("request => window.__cloneSubmit(request)", source_request)
            source_payload = page.evaluate("window.__submitted")
            assert [item["type"] for item in source_payload["content"]] == ["text", "image_url", "video_url"]
            assert "trimmed source video" in source_payload["content"][0]["text"]
            assert "ControlNet" not in source_payload["content"][0]["text"]
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_cloud_depth_payload_order_and_preflight()
