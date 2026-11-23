"""真实 HTTP 缓存下的跨域图片重复导入，不拦截网络请求。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from tests.test_dynamic_endpoints_browser import IMAGE, ROOT, sync_playwright


def test_repeated_import_bypasses_gallery_response_without_cors_headers():
    reads = []
    image_id = 'a' * 32

    class Images(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            origin = self.headers.get('Origin')
            reads.append(origin)
            self.send_response(200)
            self.send_header('Content-Type', 'image/png')
            self.send_header('Content-Length', str(len(IMAGE)))
            self.send_header('Cache-Control', 'public, max-age=3600')
            # 重现旧服务：图库的无 Origin 请求会留下不含 CORS/Vary 的缓存。
            if origin:
                self.send_header('Access-Control-Allow-Origin', origin)
            self.end_headers()
            self.wfile.write(IMAGE)

    class Page(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            path = urlparse(self.path).path
            if path == '/':
                body = b'<html><body><img id="preview"></body></html>'
                content_type = 'text/html'
            else:
                body = (ROOT / 'desktop-workbench/src' / path.lstrip('/')).read_bytes()
                content_type = 'text/javascript'
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    api = ThreadingHTTPServer(('127.0.0.1', 0), Images)
    ui = ThreadingHTTPServer(('127.0.0.1', 0), Page)
    for server in [api, ui]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page()
            page.goto(f'http://127.0.0.1:{ui.server_port}/')
            base = f'http://127.0.0.1:{api.server_port}'
            result = page.evaluate('''async ({base,id}) => {
              const url=`${base}/api/image-studio/images/${id}/file`;
              const gallery=new Image();gallery.src=url;await gallery.decode();
              let cachedReadFailed=false;
              try {await fetch(url);} catch {cachedReadFailed=true;}
              const {readImageVideoFiles}=await import('/image-video-import.js');
              const imported=[];
              for(let i=0;i<3;i++) {
                const endpoint={apiBase:base,endpointMode:'node'};
                const [file]=await readImageVideoFiles([id],{source:endpoint,endpoint:async()=>endpoint});
                const image=new Image();image.src=URL.createObjectURL(file);await image.decode();
                imported.push({name:file.name,width:image.naturalWidth});URL.revokeObjectURL(image.src);
              }
              return {cachedReadFailed,imported};
            }''', {'base': base, 'id': image_id})
            assert result['cachedReadFailed'], json.dumps(result)
            assert len(result['imported']) == 3
            assert all(item == {'name': f'qwen-{image_id}.png', 'width':32} for item in result['imported'])
            assert reads[0] is None
            assert len(reads) == 4 and all(reads[1:]), reads
            browser.close()
    finally:
        ui.shutdown()
        api.shutdown()
