from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.server import app


class DesktopCorsTests(unittest.TestCase):
    def test_tauri_origin_can_call_local_api(self) -> None:
        response = TestClient(app).options(
            "/api/config",
            headers={
                "Origin": "http://tauri.localhost",
                "Access-Control-Request-Method": "GET",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("access-control-allow-origin"),
            "http://tauri.localhost",
        )

    def test_unlisted_web_origin_is_not_granted_access(self) -> None:
        response = TestClient(app).options(
            "/api/config",
            headers={
                "Origin": "https://example.com",
                "Access-Control-Request-Method": "GET",
            },
        )

        self.assertNotIn("access-control-allow-origin", response.headers)


if __name__ == "__main__":
    unittest.main()
