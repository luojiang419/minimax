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
            script += "\nwindow.__cloneSubmit=request=>submitCloneCloud(request,{apiBase:API,engine:runtime.settings?.generation_engine,ownerId:null,referenceType:runtime.settings?.cloud_clone_reference_type || 'source'},{submitting:async()=>{}}); window.__cloneRuntime=runtime;\n"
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
                else:
                    kind = "video/mp4"
                    data = b"reference-video"
                route.fulfill(status=200, body=data, content_type=kind,
                              headers={"Access-Control-Allow-Origin": "*"})

            page.route("http://127.0.0.1:7860/api/clone/**", media)
            page.goto(f"http://127.0.0.1:{server.server_port}")
            page.wait_for_function("typeof window.__cloneSubmit==='function'")
            request = {"depth_id": "depth", "background_image_id": "background",
                       "reference_type": "depth", "scene_text": "场景图A是雨夜街道",
                       "people": [{"images": ["person"]}], "prompt": "auto", "manual_prompt": False,
                       "duration": 8, "cloud_resolution": "768P", "cloud_ratio": "16:9", "output_duration": 8,
                       "cloud_plan": {"schema": "clone.cloud-depth/v2",
                           "reference_type": "depth", "depth_id": "depth", "background_image_id": "background",
                           "people_image_ids": ["person"], "scene_text": "场景图A是雨夜街道",
                           "source_prompt": "", "prompt": "Qwen scene plan"}}
            page.evaluate("window.__cloneRuntime.settings={generation_engine:'compshare_h3',cloud_clone_reference_type:'depth'}")
            page.evaluate("request => window.__cloneSubmit(request)", request)
            payload = page.evaluate("window.__submitted")
            assert [item["type"] for item in payload["content"]] == [
                "text", "image_url", "image_url", "video_url"]
            assert [item.get("role") for item in payload["content"][1:]] == [
                "reference_image", "reference_image", "reference_video"]
            assert payload["content"][0]["text"] == "Qwen scene plan"
            assert payload["use_context_ir"] is True
            page.evaluate("window.__submitted=null")
            bad = {**request, "scene_text": "变更后的说明"}
            reason = page.evaluate("request => window.__cloneSubmit(request).then(()=>'',error=>String(error))", bad)
            assert "重新规划" in reason
            assert page.evaluate("window.__submitted") is None
            page.evaluate("window.__cloneRuntime.settings.cloud_clone_reference_type='source'")
            source_request = {"depth_id": "depth", "reference_type": "source",
                              "people": [{"images": ["person"]}], "prompt": "Original source prompt",
                              "duration": 8, "cloud_resolution": "768P", "cloud_ratio": "16:9", "output_duration": 8}
            page.evaluate("request => window.__cloneSubmit(request)", source_request)
            source_payload = page.evaluate("window.__submitted")
            assert [item["type"] for item in source_payload["content"]] == ["text", "image_url", "video_url"]
            assert "trimmed source video" in source_payload["content"][0]["text"]
            assert "ControlNet" not in source_payload["content"][0]["text"]
            page.evaluate("window.__submitted=null")
            incompatible = {**source_request, "generation_goal": "replace"}
            reason = page.evaluate("request => window.__cloneSubmit(request).then(()=>'',error=>String(error))", incompatible)
            assert "人物替换请使用深度参考" in reason
            assert page.evaluate("window.__submitted") is None
            region = {**source_request, "reference_mode": "region_video", "generation_goal": "replace"}
            reason = page.evaluate("request => window.__cloneSubmit(request).then(()=>'',error=>String(error))", region)
            assert "仅支持本地" in reason
            assert page.evaluate("window.__submitted") is None
            direct_source = {**source_request, "reference_mode": "source_video",
                             "source_id": "source", "start": 1, "end": 7}
            direct_source.pop("depth_id")
            page.evaluate("request => window.__cloneSubmit(request)", direct_source)
            assert [item["type"] for item in page.evaluate("window.__submitted")["content"]] == [
                "text", "image_url", "video_url"]
            direct_depth = {**request, "reference_mode": "depth_video",
                            "source_id": "uploaded-depth", "start": 1, "end": 7}
            direct_depth.pop("depth_id")
            direct_depth["cloud_plan"] = {
                **request["cloud_plan"], "depth_id": None, "reference_mode": "depth_video",
                "source_id": "uploaded-depth", "start": 1, "end": 7,
            }
            page.evaluate("request => window.__cloneSubmit(request)", direct_depth)
            assert [item["type"] for item in page.evaluate("window.__submitted")["content"]] == [
                "text", "image_url", "image_url", "video_url"]
            lightweight = {**direct_source, "reference_mode": "prompt_video", "generation_goal": "replace",
                           "reference_type": "depth", "supplement": {"text": "保留墨镜", "target": {"kind": "all"}}}
            lightweight["people"] = [{"position": "left", "images": ["front", "side"]},
                                     {"position": "right", "images": ["second"]}]
            media_requests = []
            page.on("request", lambda request: media_requests.append(request.url))
            page.evaluate("request => window.__cloneSubmit(request)", lightweight)
            payload = page.evaluate("window.__submitted")
            assert [item["type"] for item in payload["content"]] == [
                "text", "image_url", "image_url", "image_url", "video_url"]
            text = payload["content"][0]["text"]
            assert "retention_analysis" in text
            assert "screen left" in text and "screen right" in text
            assert "<Picture 3>" in text and "<Picture 4>" not in text
            assert text.count("保留墨镜") == 1
            assert any("/assets/source/clip?start=1&end=7" in url for url in media_requests)
            assert not any("/cloud-plan" in url or "/cloud-depth" in url for url in media_requests)
            materials = {**lightweight, 'input_mode': 'materials', 'reference_images': ['cup', 'duck'],
                         'prompt': 'Use <Picture 2> in <Video 1> and preserve the colors of <Picture 1>.',
                         'user_prompt': '使用 @ 素材修改鸭子与杯子', 'auto_prompt': False}
            materials.pop('people')
            materials.pop('supplement')
            page.evaluate("request => window.__cloneSubmit(request)", materials)
            payload = page.evaluate('window.__submitted')
            assert [item['type'] for item in payload['content']] == ['text', 'image_url', 'image_url', 'video_url']
            assert payload['content'][0]['text'] == materials['prompt']
            assert 'Subject' not in payload['content'][0]['text']
            no_images = {**materials, 'reference_images': [], 'prompt': 'Restyle <Video 1> as watercolor.'}
            page.evaluate("request => window.__cloneSubmit(request)", no_images)
            assert [item['type'] for item in page.evaluate('window.__submitted')['content']] == ['text', 'video_url']
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_cloud_depth_payload_order_and_preflight()
