"""正式页面验证上传、多视图单槽位、目标切换及实际提交快照；API 隔离。"""

import json
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".tmp/ui-test-deps"))
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

from app.clone_depth_runtime import find_tool


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

    def log_message(self, *_args):
        pass


def test_upload_goal_and_submission_contract():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    submissions = []
    try:
        with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
            video = Path(temp) / "source.mp4"
            subprocess.run([find_tool(ROOT, "ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=128x96:r=24:d=6", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)], check=True)
            multiview = Path(temp) / "multiview.png"
            image = Image.new("RGB", (300, 100), "white")
            draw = ImageDraw.Draw(image)
            for left in (30, 130, 230):
                draw.rectangle((left, 10, left + 30, 90), fill="red")
            image.save(multiview)
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            tasks = []

            def api(route):
                url = urlsplit(route.request.url).path
                if url.endswith("/config"):
                    route.fulfill(json={"settings": {"reference_mode": "source_video", "depth_mode": "portrait", "depth_model": "base", "steps": 20, "seed": "", "upscale": False}, "resolutions": ["0.2MP 4:3 - 512x384"], "models": {}})
                elif url.endswith("/assets"):
                    is_video = b'name="kind"\r\n\r\nvideo' in route.request.post_data_buffer
                    route.fulfill(json={"id": "source" if is_video else "multiview", "name": "source.mp4" if is_video else "multiview.png"})
                elif "/tasks/depth" in url and route.request.method == "POST":
                    body = route.request.post_data_json
                    task = {"id": "depth-ready", "kind": "depth", "status": "done", "percent": 100, "request": body, "result": {"duration": body["end"] - body["start"]}}
                    tasks.append(task)
                    route.fulfill(json=task)
                elif url.endswith('/tasks/region') and route.request.method == 'POST':
                    body = route.request.post_data_json
                    task = {'id':'region-ready','kind':'region','status':'done','percent':100,'request':body,
                            'result':{'duration':body['end']-body['start'],'missing_frames':0}}
                    tasks.append(task)
                    route.fulfill(json=task)
                elif url.endswith("/tasks/generate"):
                    submissions.append(route.request.post_data_json)
                    route.fulfill(json={"id": "submitted", "kind": "generate", "status": "queued"})
                elif url.endswith("/tasks/depth-ready"):
                    route.fulfill(json=next(t for t in tasks if t['id']=='depth-ready'))
                elif url.endswith('/tasks/region-ready'):
                    route.fulfill(json=next(t for t in tasks if t['id']=='region-ready'))
                elif url.endswith("/tasks"):
                    route.fulfill(json={"items": tasks, "paused": False})
                else:
                    route.fulfill(json={})

            page.route("**/api/clone/**", api)
            page.goto(f"http://127.0.0.1:{server.server_port}/clone-center/")
            expect(page.locator("#generationGoal")).to_have_value("replace")
            expect(page.locator("#referenceMode")).to_have_value("prompt_video")
            page.locator("#videoFile").set_input_files(str(video))
            page.locator("#single").click()
            page.locator("#imageFiles").set_input_files(str(multiview))
            expect(page.locator("#generate")).to_be_enabled()
            expect(page.locator("[data-image-slot]")).to_have_count(1)
            page.locator("#generationGoal").select_option("reference")
            expect(page.locator("#useRecommended")).to_be_visible()
            expect(page.locator("#generate")).to_be_enabled()
            page.locator("#generate").click()
            page.wait_for_function("document.querySelector('#generate').textContent === '生成自由参考视频'")
            assert submissions[-1]["generation_goal"] == "reference"
            assert submissions[-1]["reference_mode"] == "source_video"
            assert submissions[-1]["people"][0]["images"] == ["multiview"]
            page.locator("#useRecommended").click()
            expect(page.locator("#referenceMode")).to_have_value("prompt_video")
            expect(page.locator("#generate")).to_be_enabled()
            page.locator("#referenceMode").select_option("extracted_depth")
            expect(page.locator("#referenceMode")).to_have_value("extracted_depth")
            expect(page.locator("#generate")).to_be_disabled()
            page.locator("#extract").click()
            expect(page.locator("#generate")).to_be_enabled(timeout=15000)
            page.locator("#parametersToggle").click()
            page.locator("#controlStrength").fill("1.5")
            page.locator("#generate").click()
            page.wait_for_function("document.querySelector('#generate').textContent === '开始替换人物'")
            assert len(submissions) == 2
            assert submissions[-1]["generation_goal"] == "replace"
            assert submissions[-1]["depth_id"] == "depth-ready"
            assert submissions[-1]["control_strength"] == 1.5
            assert "source_id" not in submissions[-1]
            page.locator('#referenceMode').select_option('region_video')
            expect(page.locator('#regionOptions')).to_be_visible()
            page.locator('#outTime').fill('2')
            page.locator('#outTime').press('Tab')
            page.locator('#regionStart').fill('0')
            page.locator('#regionEnd').fill('0.833333')
            page.locator('#regionOptions summary').click()
            page.locator('#regionLeft').fill('20')
            page.locator('#regionTop').fill('10')
            page.locator('#regionRight').fill('75')
            page.locator('#regionBottom').fill('95')
            page.locator('#regionFill').select_option('box')
            page.locator('#regionAdd').click()
            expect(page.locator('#regionList .region-row')).to_have_count(1)
            page.get_by_role('button',name='编辑演员区域 1',exact=True).click()
            page.locator('#regionEnd').fill('0.75')
            page.locator('#regionAdd').click()
            expect(page.locator('#regionList .region-row')).to_have_count(1)
            expect(page.locator('#regionList .region-row span')).to_contain_text('0.750')
            expect(page.locator('#generate')).to_be_disabled()
            page.locator('#regionPrepare').click()
            expect(page.locator('#regionConfirm')).to_be_enabled(timeout=15000)
            expect(page.locator('#generate')).to_be_disabled()
            page.locator('#regionConfirm').check()
            expect(page.locator('#generate')).to_be_enabled()
            page.locator('#generate').click()
            page.wait_for_function("document.querySelector('#generate').textContent === '开始替换人物'")
            assert len(submissions)==3
            assert submissions[-1]['reference_mode']=='region_video'
            assert submissions[-1]['region_id']=='region-ready'
            assert submissions[-1]['region_confirmed'] is True
            assert tasks[-1]['request']['regions'][0]['box']==[.2,.1,.75,.95]
            assert tasks[-1]['request']['regions'][0]['fill']=='box'
            page.locator('#referenceMode').select_option('prompt_video')
            expect(page.locator('#generate')).to_be_enabled()
            expect(page.locator('#generate')).to_have_text('开始轻量克隆')
            expect(page.locator('#depthExtractionOptions')).to_be_hidden()
            expect(page.locator('#regionOptions')).to_be_hidden()
            expect(page.locator('#cloneContract, #readyTitle, #readyDetail')).to_have_count(0)
            page.locator('#supplement-editor').fill('保留墨镜和原片背景')
            page.locator('#lightweightPromptOpen').click()
            expect(page.locator('#lightweightPromptText')).to_be_visible()
            assert '保留墨镜和原片背景' in page.locator('#lightweightPromptText').input_value()
            page.locator('#lightweightPromptClose').click()
            page.locator('#generate').click()
            page.wait_for_function("document.querySelector('#generate').textContent === '开始轻量克隆'")
            assert len(submissions) == 4
            assert submissions[-1]['reference_mode'] == 'prompt_video'
            assert submissions[-1]['source_id'] == 'source'
            assert submissions[-1]['generation_goal'] == 'replace'
            assert submissions[-1]['upscale'] is False
            assert submissions[-1]['analysis_id'] is None
            if page.locator('#parametersToggle').get_attribute('aria-expanded') == 'true':
                page.locator('#parametersToggle').click()
            expect(page.locator('#toast')).to_be_hidden(timeout=5000)
            assert not errors, errors
            for width in (1280, 390):
                page.set_viewport_size({"width": width, "height": 844})
                if width == 390:
                    page.locator('[data-clone-mobile-target="workspace"]').click()
                    page.locator('#assetsToggle').click()
                expect(page.locator("#generate")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                screenshot_dir = ROOT / 'outputs/clone-lightweight-validation'
                screenshot_dir.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(screenshot_dir / f'page-{width}.png'), full_page=True)
            out = ROOT / "outputs/clone-identity-experience"
            out.mkdir(parents=True, exist_ok=True)
            (out / "browser-evidence.json").write_text(json.dumps(submissions, ensure_ascii=False, indent=2), encoding="utf-8")
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_upload_goal_and_submission_contract()
