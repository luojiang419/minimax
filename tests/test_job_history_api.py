from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.jobs import Job
from app.server import app


class JobHistoryApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    @patch("app.server.jobs.list_job_history")
    def test_history_endpoint_returns_persisted_jobs(self, list_history) -> None:
        list_history.return_value = {
            "items": [
                {
                    "id": "job-1",
                    "status": "done",
                    "error": None,
                    "output": "/outputs/result.mp4",
                }
            ],
            "total": 1,
            "offset": 0,
            "limit": 20,
            "next_offset": 1,
            "has_more": False,
            "order": "desc",
            "status": "done",
        }

        response = self.client.get(
            "/api/job-history?offset=0&limit=20&status=done&order=desc"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["id"], "job-1")
        list_history.assert_called_once_with(offset=0, limit=20, status="done", order="desc")

    @patch("app.server.jobs.list_job_history", side_effect=ValueError("任务状态筛选值无效"))
    def test_invalid_history_filter_returns_400(self, _list_history) -> None:
        response = self.client.get("/api/job-history?status=invalid")

        self.assertEqual(response.status_code, 400)
        self.assertIn("状态筛选", response.json()["detail"])

    def test_download_by_job_id_returns_attachment(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            video = output_dir / "result.mp4"
            video.write_bytes(b"video-content")
            job = Job(id="job-1", status="done", output="/outputs/result.mp4")
            with patch("app.server.WEB_OUTPUT_DIR", output_dir), patch(
                "app.server.jobs.get", return_value=job
            ):
                response = self.client.get("/api/jobs/job-1/download")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"video-content")
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertIn("result.mp4", response.headers["content-disposition"])

    @patch("app.server.jobs.get", return_value=None)
    def test_download_unknown_job_returns_404(self, _get_job) -> None:
        response = self.client.get("/api/jobs/missing/download")

        self.assertEqual(response.status_code, 404)

    @patch("app.server.jobs.get", return_value=Job(id="job-1", status="running"))
    def test_download_unfinished_job_returns_409(self, _get_job) -> None:
        response = self.client.get("/api/jobs/job-1/download")

        self.assertEqual(response.status_code, 409)

    @patch(
        "app.server.jobs.get",
        return_value=Job(id="job-1", status="done", output="/outputs/../secret.mp4"),
    )
    def test_download_rejects_traversal_from_database(self, _get_job) -> None:
        response = self.client.get("/api/jobs/job-1/download")

        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
