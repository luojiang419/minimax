"""局域网归档读取中文文件名作品：本机与执行节点之间的 URL 必须编码，否则任务一直停在“生成中”。"""
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
import urllib.request

from app.lan import LanRuntime, url_path


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def test_url_path_encodes_once():
    assert url_path('/outputs/本地H3-394-LWai.mp4') == '/outputs/%E6%9C%AC%E5%9C%B0H3-394-LWai.mp4'
    assert url_path(url_path('/outputs/本地H3-394-LWai.mp4')) == url_path('/outputs/本地H3-394-LWai.mp4')
    assert url_path('/outputs/a b.mp4') == '/outputs/a%20b.mp4'


def test_media_digest_reads_chinese_output_filename(tmp_path):
    (tmp_path / 'outputs').mkdir()
    (tmp_path / 'outputs/本地H3-394-LWai.mp4').write_bytes(b'video-bytes')
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        runtime = SimpleNamespace(local_url=f'http://127.0.0.1:{server.server_port}', internal_key='k',
                                  opener=urllib.request.build_opener(urllib.request.ProxyHandler({})))
        result = LanRuntime.media_digest(runtime, '/outputs/本地H3-394-LWai.mp4')
        assert result['size'] == len(b'video-bytes')
    finally:
        server.shutdown()
        server.server_close()
