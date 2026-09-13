from __future__ import annotations

from io import BytesIO
import unittest

from fastapi.testclient import TestClient
from PIL import Image

from app.server import app


class ReferenceThumbnailApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_reference_thumbnail_is_small_jpeg(self) -> None:
        source = BytesIO()
        Image.new("RGB", (2400, 1600), "#36a98f").save(source, format="PNG")

        response = self.client.post(
            "/api/reference-thumbnail",
            files={"image": ("large.png", source.getvalue(), "image/png")},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "image/jpeg")
        with Image.open(BytesIO(response.content)) as thumbnail:
            self.assertEqual(thumbnail.format, "JPEG")
            self.assertLessEqual(max(thumbnail.size), 384)
            self.assertEqual(thumbnail.size, (384, 256))

    def test_reference_thumbnail_rejects_invalid_image(self) -> None:
        response = self.client.post(
            "/api/reference-thumbnail",
            files={"image": ("invalid.png", b"not an image", "image/png")},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "参考图格式无效")
