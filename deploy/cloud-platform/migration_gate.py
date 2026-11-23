"""切换期间在本机保持连接，路由就绪后原样转发一次；不解析或重试业务请求。"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import select
import socket
import socketserver
import ssl
import time


class MigrationGate(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, route_file: Path, ca_file: str | None = None, wait_seconds: float = 120):
        self.route_file = route_file
        self.ca_file = ca_file
        self.wait_seconds = wait_seconds
        super().__init__(address, GateConnection)


class GateConnection(socketserver.BaseRequestHandler):
    def handle(self):
        upstream = None
        try:
            deadline = time.monotonic() + self.server.wait_seconds
            while not self.server.route_file.is_file():
                if time.monotonic() >= deadline:
                    self.request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nRetry-After: 3\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                    return
                time.sleep(0.05)
            route = json.loads(self.server.route_file.read_text(encoding="utf-8"))
            host, port = route["host"], route["port"]
            if (host, port, bool(route.get("tls"))) not in {
                ("127.0.0.1", 8787, False), ("129.204.32.182", 8443, True)
            }:
                raise ValueError("unsupported migration route")
            upstream = socket.create_connection((host, port), timeout=15)
            if route.get("tls"):
                upstream = ssl.create_default_context(cafile=self.server.ca_file).wrap_socket(upstream, server_hostname=host)
            upstream.settimeout(180)
            self.request.settimeout(180)
            # 原样传输也支持 WebSocket；不因网络错误重放 POST，保留幂等键及令牌。
            while True:
                pending = isinstance(upstream, ssl.SSLSocket) and upstream.pending()
                readable, _, _ = select.select([self.request, upstream], [], [], 0 if pending else 1)
                if pending and upstream not in readable:
                    readable.append(upstream)
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    (upstream if source is self.request else self.request).sendall(data)
        except (OSError, ValueError, KeyError):
            logging.error("migration connection closed; request was not retried")
        finally:
            if upstream is not None:
                upstream.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18789)
    parser.add_argument("--route-file", required=True, type=Path)
    parser.add_argument("--ca-file")
    parser.add_argument("--wait-seconds", type=float, default=120)
    args = parser.parse_args()
    with MigrationGate(("127.0.0.1", args.port), args.route_file, args.ca_file, args.wait_seconds) as gate:
        gate.serve_forever()


if __name__ == "__main__":
    main()
