from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import server


class BackendStartApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(server.app)

    def test_start_endpoint_returns_submitted_state(self) -> None:
        expected = {
            "ok": True,
            "message": "正在确认 ComfyUI 单实例并启动后端",
            "backend_start": {"state": "starting", "attempt": 1},
        }
        with patch.object(server.jobs, "request_backend_start", return_value=expected) as request:
            response = self.client.post("/api/comfy/start", json={})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        request.assert_called_once_with()

    def test_status_exposes_backend_start_state(self) -> None:
        expected = {
            "ready": False,
            "backend": {"state": "offline"},
            "backend_start": {"state": "starting", "attempt": 2},
        }
        with patch.object(server.jobs, "status_summary", return_value=expected):
            response = self.client.get("/api/status")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["backend_start"]["state"], "starting")


if __name__ == "__main__":
    unittest.main()
