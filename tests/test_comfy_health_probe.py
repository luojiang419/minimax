"""后端存活不能依赖 CUDA 资源统计或触发生成。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.comfy_client import ComfyClient


def test_health_uses_real_lightweight_get_without_gpu_statistics():
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            body = json.dumps({'exec_info': {'queue_remaining': 0}}).encode()
            self.send_response(200 if self.path == '/prompt' else 503)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = ComfyClient()
    client.base_url = f'http://127.0.0.1:{server.server_port}'
    try:
        assert client.probe()['ready'] is True
        assert client._is_ready() is True
        assert requests == ['/prompt', '/prompt']
    finally:
        client._startup_executor.shutdown()
        server.shutdown()
        server.server_close()
