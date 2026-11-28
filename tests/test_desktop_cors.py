from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.server import app


class DesktopCorsTests(unittest.TestCase):
    def test_editor_credentials_are_allowed_for_trusted_desktop_origins(self) -> None:
        client = TestClient(app)
        for origin in ('tauri://localhost', 'http://tauri.localhost', 'https://tauri.localhost'):
            with self.subTest(origin=origin):
                preflight = client.options('/api/image-studio/atlas/documents', headers={
                    'Origin': origin, 'Access-Control-Request-Method': 'POST',
                    'Access-Control-Request-Headers': 'content-type',
                })
                self.assertEqual(preflight.status_code, 200)
                self.assertEqual(preflight.headers.get('access-control-allow-credentials'), 'true')
                # 简单 multipart 上传和预检后的 JSON 提交都需要实际响应允许凭据。
                response = client.get('/api/image-studio/atlas/capabilities', headers={'Origin': origin})
                self.assertEqual(response.headers.get('access-control-allow-origin'), origin)
                self.assertEqual(response.headers.get('access-control-allow-credentials'), 'true')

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
