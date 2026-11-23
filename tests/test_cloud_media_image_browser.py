"""真实浏览器压缩超限图片，保留像素/透明度并生成可用 Data URL。"""
import base64
import io
import sys
import threading
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright  # noqa: E402


class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(ROOT/'desktop-workbench/src'),**kwargs)
    def log_message(self,*_args):
        pass
    def do_GET(self):
        if self.path!='/fixture':
            return super().do_GET()
        data=b'''<!doctype html><input type="file" id="file"><script type="module">
          import {buildCloudPayload} from './cloud-h3.js';window.build=buildCloudPayload;
          </script>'''
        self.send_response(200)
        self.send_header('Content-Type','text/html')
        self.end_headers()
        self.wfile.write(data)


def test_oversize_image_is_reencoded_without_losing_transparency(tmp_path):
    source=tmp_path/'large.png'
    Image.new('RGBA',(128,128),(30,90,180,96)).save(source)
    # 浏览器实际读取大于 30 MiB 的文件，PNG 解码器忽略 IEND 后的填充。
    with source.open('ab') as stream:
        stream.truncate(31*1024*1024)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page()
            page.goto(f'http://127.0.0.1:{server.server_port}/fixture')
            page.wait_for_function("typeof window.build==='function'")
            page.locator('#file').set_input_files(str(source))
            payload=page.evaluate('''()=>window.build({prompt:'保留参考图',resolution:'480P|16:9',duration:5,
              mode:'keyframes',frames:{first_frame:{file:document.querySelector('#file').files[0]}}})''')
            url=payload['content'][1]['image_url']['url']
            assert url.startswith('data:image/png;base64,')
            data=base64.b64decode(url.split(',',1)[1])
            assert len(data)<30*1024*1024
            with Image.open(io.BytesIO(data)) as image:
                pixel=image.getpixel((64,64))
                assert image.size==(128,128) and pixel[3]==96
                assert all(abs(actual-expected)<=1 for actual,expected in zip(pixel[:3],(30,90,180)))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
