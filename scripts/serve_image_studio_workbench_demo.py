"""在浏览器运行真实桌面前端，创作请求转发至演示 API，不启动第二个任务管理器。"""

from __future__ import annotations

import argparse
import json
import mimetypes
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "desktop-workbench/src"


def serve(upstream: str, port: int):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def send(self, body, content_type, status=200):
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except ConnectionError:
                pass

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/_demo/bridge.js":
                return self.send(
                    (ROOT / "scripts/image-studio-workbench-bridge.js").read_bytes(),
                    "text/javascript; charset=utf-8",
                )
            if path == "/_demo/info":
                return self.send(
                    json.dumps(
                        {"root": str(ROOT), "output": str(ROOT / "outputs/web")}
                    ).encode(),
                    "application/json",
                )
            if path.startswith(
                (
                    "/api/",
                    "/v1/",
                    "/outputs/",
                    "/image-studio/",
                    "/assets/",
                    "/clone-center/",
                )
            ):
                return self.proxy()
            target = (FRONTEND / urllib.parse.unquote(path).lstrip("/")).resolve()
            if not target.is_relative_to(FRONTEND.resolve()):
                return self.send(b"Not found", "text/plain", 404)
            if path == "/":
                html = (FRONTEND / "index.html").read_text(encoding="utf-8")
                html = html.replace(
                    "</head>", '<script src="/_demo/bridge.js"></script></head>', 1
                )
                return self.send(html.encode(), "text/html; charset=utf-8")
            if target.is_file():
                return self.send(
                    target.read_bytes(),
                    mimetypes.guess_type(target.name)[0] or "application/octet-stream",
                )
            return self.send(b"Not found", "text/plain", 404)

        def proxy(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length else None
            headers = {
                name: self.headers[name]
                for name in ("Content-Type", "Range")
                if self.headers.get(name)
            }
            request = urllib.request.Request(
                upstream + self.path, data=body, headers=headers, method=self.command
            )
            try:
                with opener.open(request, timeout=180) as response:
                    self.send_response(response.status)
                    for name in (
                        "Content-Type",
                        "Content-Length",
                        "Content-Range",
                        "Accept-Ranges",
                        "Content-Disposition",
                    ):
                        if response.headers.get(name):
                            self.send_header(name, response.headers[name])
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    while chunk := response.read(256 * 1024):
                        self.wfile.write(chunk)
            except urllib.error.HTTPError as exc:
                self.send(
                    exc.read(),
                    exc.headers.get("Content-Type", "application/json"),
                    exc.code,
                )
            except ConnectionError:
                pass
            except OSError:
                self.send(b'{"detail":"Demo API unavailable"}', "application/json", 502)

        def do_POST(self):
            if urllib.parse.urlsplit(self.path).path.startswith(("/api/", "/v1/")):
                return self.proxy()
            self.send(b"Not found", "text/plain", 404)

        do_DELETE = do_POST

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream", default="http://127.0.0.1:7871")
    parser.add_argument("--port", type=int, default=7872)
    args = parser.parse_args()
    serve(args.upstream.rstrip("/"), args.port)
