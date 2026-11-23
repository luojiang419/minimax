"""隔离运行真实桌面源码的分段编辑预览，不代理正式服务或提交生成。"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'desktop-workbench/src'
FIXTURES = ROOT / 'prototypes/clone-center/assets'
_interval_clients = {}
_interval_lock = threading.Lock()


def interval_client(port):
    with _interval_lock:
        if port not in _interval_clients:
            import sys
            sys.path.insert(0,str(ROOT))
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
            from app.clone_center import CloneManager, install_routes

            class NoGeneration:
                _comfy = None
                def create(self, *_args, **_kwargs):
                    raise RuntimeError('隔离切片验证不执行 H3')

            # 自动化测试端口与用户正在操作的演示端口不能共用任务数据库。
            runtime=ROOT/'.tmp/interval-workbench/runtime'/str(port)
            manager=CloneManager(NoGeneration(),lambda value:value,root=runtime/'clone')
            api=FastAPI()
            install_routes(api,manager.jobs,lambda value:value,manager=manager,interval_generation=False,interval_output_dir=runtime/'outputs')
            _interval_clients[port]=TestClient(api)
        return _interval_clients[port]


class PreviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SOURCE), **kwargs)

    def log_message(self, *_args):
        pass

    def send_data(self, data, content_type='application/json; charset=utf-8', status=200, extra=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(data)
        except ConnectionError:
            pass

    def file(self, path):
        total = path.stat().st_size
        start, end, status = 0, total - 1, 200
        requested = self.headers.get('Range')
        if requested:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', requested)
            if not match or not any(match.groups()):
                return self.send_data(b'', status=416, extra={'Content-Range': f'bytes */{total}'})
            if match[1]:
                start = int(match[1])
                end = min(int(match[2]) if match[2] else end, end)
            else:
                start = max(0, total - int(match[2]))
            if start >= total or end < start:
                return self.send_data(b'', status=416, extra={'Content-Range': f'bytes */{total}'})
            status = 206
        with path.open('rb') as source:
            source.seek(start)
            data = source.read(end - start + 1)
        headers = {'Accept-Ranges': 'bytes'}
        if status == 206:
            headers['Content-Range'] = f'bytes {start}-{end}/{total}'
        return self.send_data(data, mimetypes.guess_type(path.name)[0] or 'application/octet-stream', status, headers)

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if path.startswith('/api/clone/interval-batches/') or re.fullmatch(r'/api/clone/assets/[a-f0-9]{32}/media',path):
            return self.interval_api()
        if path == '/_segment-demo/bridge.js':
            return self.file(ROOT / 'scripts/segment-workbench-preview-bridge.js')
        if path == '/_segment-demo/info':
            return self.send_data({'root': str(ROOT), 'source': str(SOURCE), 'mode': 'isolated-source-preview', 'generation_enabled': False})
        fixtures = {'source.mp4': 'sample.mp4', 'person.jpg': 'reference-example.jpg', 'outfit.jpg': 'poster.jpg'}
        if path.startswith('/_segment-demo/') and path.rsplit('/', 1)[-1] in fixtures:
            return self.file(FIXTURES / fixtures[path.rsplit('/', 1)[-1]])
        if path in ('/', '/index.html', '/clone-center/', '/clone-center/index.html', '/clone-center/legacy.html'):
            source = SOURCE / (('clone-center/legacy.html' if path.endswith('legacy.html') else 'clone-center/index.html') if path.startswith('/clone-center') else 'index.html')
            html = source.read_text(encoding='utf-8').replace('</head>', '<script src="/_segment-demo/bridge.js"></script></head>', 1)
            return self.send_data(html.encode('utf-8'), 'text/html; charset=utf-8')
        if path in ('/api/config', '/api/clone/config'):
            resolutions = list(dict.fromkeys(re.findall(r'<option value="([^"<>]+\d+x\d+[^"<>]*)"', (SOURCE / 'clone-center/legacy.html').read_text(encoding='utf-8'))))
            return self.send_data({'resolutions': resolutions, 'models': {}, 'defaults': {'duration': 12, 'steps': 20, 'resolution': '0.6MP 16:9 - 1056x608'},
                                   'settings': {'steps': 20, 'seed': '', 'upscale': False, 'depth_mode': 'portrait', 'depth_model': 'small'},
                                   'acceleration_mode': 'standard', 'nsfw_enabled': False})
        if path.startswith('/api/'):
            return self.send_data({'items': [], 'jobs': [], 'total': 0, 'paused': False, 'running': False,
                                   'ready': False, 'generation_enabled': False, 'message': '分段编辑隔离预览，尚未连接生成服务'})
        if path == '/favicon.ico':
            return self.send_data(b'', 'image/x-icon', 204)
        target = (SOURCE / path.lstrip('/')).resolve()
        if target.is_relative_to(SOURCE.resolve()) and target.is_file():
            return self.file(target)
        return self.send_data({'detail': '未找到预览资源'}, status=404)

    def do_POST(self):
        path=urlsplit(self.path).path
        if path=='/api/clone/assets' or path.startswith('/api/clone/interval-batches'):
            return self.interval_api()
        self.send_data({'detail': '隔离界面预览未连接生成服务，请使用“预览分段生成方案”检查各段设置。'}, status=409)

    def interval_api(self):
        length=int(self.headers.get('Content-Length','0'))
        if length>1024*1024*1024:
            return self.send_data({'detail':'视频最大 1GB'},status=413)
        body=self.rfile.read(length) if length else None
        headers={key:self.headers[key] for key in ('Content-Type','Range') if self.headers.get(key)}
        response=interval_client(self.server.server_port).request(self.command,self.path,content=body,headers=headers)
        return self.send_data(response.content,response.headers.get('content-type','application/json'),response.status_code,
                              {key:value for key,value in response.headers.items() if key.lower() in ('content-range','accept-ranges')})

    do_PUT = do_POST
    do_DELETE = do_POST


def serve(port=18796):
    server = ThreadingHTTPServer(('127.0.0.1', port), PreviewHandler)
    print(f'http://127.0.0.1:{server.server_port}/', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18796)
    serve(parser.parse_args().port)
