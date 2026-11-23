"""请求须等到新路由就绪且只发送一次，防止切换过程中重复充值／任务提交。"""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("migration_gate", Path(__file__).resolve().parents[1] / "deploy/cloud-platform/migration_gate.py")
gate_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate_module)


class MigrationGateTest(unittest.TestCase):
    def test_held_post_is_forwarded_once_with_headers_and_body(self):
        received = []

        class Backend(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                received.append((self.path, self.headers["Authorization"], self.headers["Idempotency-Key"], body))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *_):
                pass

        backend = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        threading.Thread(target=backend.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as temp:
                route = Path(temp) / "ready.json"
                with gate_module.MigrationGate(("127.0.0.1", 0), route, wait_seconds=3) as gate:
                    threading.Thread(target=gate.serve_forever, daemon=True).start()
                    real_connect = gate_module.socket.create_connection
                    def connect(address, *args, **kwargs):
                        return real_connect(("127.0.0.1", backend.server_port) if address == ("127.0.0.1", 8787) else address, *args, **kwargs)
                    body = b'{"amount_yuan":1}'
                    response = []
                    def post():
                        client = http.client.HTTPConnection(*gate.server_address, timeout=5)
                        client.request("POST", "/recharge-orders?source=old", body, {"Authorization": "Bearer fixture", "Idempotency-Key": "same-request"})
                        result = client.getresponse()
                        response.append((result.status, result.read()))
                        client.close()
                    with patch.object(gate_module.socket, "create_connection", side_effect=connect):
                        thread = threading.Thread(target=post)
                        thread.start()
                        time.sleep(0.15)
                        self.assertEqual(received, [])
                        route.write_text(json.dumps({"host": "127.0.0.1", "port": 8787, "tls": False}), encoding="utf-8")
                        thread.join(timeout=5)
                    gate.shutdown()
                    self.assertEqual(response, [(200, b"ok")])
                    self.assertEqual(received, [("/recharge-orders?source=old", "Bearer fixture", "same-request", body)])
        finally:
            backend.shutdown()
            backend.server_close()

    def test_not_ready_returns_retryable_error_without_connecting_upstream(self):
        with tempfile.TemporaryDirectory() as temp:
            with gate_module.MigrationGate(("127.0.0.1", 0), Path(temp)/"absent", wait_seconds=0.05) as gate:
                threading.Thread(target=gate.serve_forever, daemon=True).start()
                client = http.client.HTTPConnection(*gate.server_address, timeout=3)
                client.request("GET", "/health")
                response = client.getresponse()
                self.assertEqual(response.status, 503)
                self.assertEqual(response.getheader("Retry-After"), "3")
                response.read()
                client.close()
                gate.shutdown()
