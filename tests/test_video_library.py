from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.library import count_video_files, invalidate_video_index, paginate_video_files
from app.server import works


class VideoLibraryPaginationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.output_dir = Path(self.temp_dir.name)
        self.base_time = 1_700_000_000
        for index in range(250):
            path = self.output_dir / f"video_{index:03d}.mp4"
            path.touch()
            timestamp = self.base_time + index
            os.utime(path, (timestamp, timestamp))
        (self.output_dir / "ignore.txt").touch()
        self.works = [
            {
                "id": "known-work",
                "filename": "video_249.mp4",
                "prompt": "known prompt",
                "completed_at": self.base_time + 249,
            }
        ]

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_descending_pages_are_capped_at_one_hundred(self) -> None:
        first = paginate_video_files(self.output_dir, self.works, offset=0, limit=100, order="desc")
        second = paginate_video_files(self.output_dir, self.works, offset=100, limit=100, order="desc")
        third = paginate_video_files(self.output_dir, self.works, offset=200, limit=100, order="desc")

        self.assertEqual(first["total"], 250)
        self.assertEqual(len(first["items"]), 100)
        self.assertEqual(len(second["items"]), 100)
        self.assertEqual(len(third["items"]), 50)
        self.assertEqual(first["items"][0]["filename"], "video_249.mp4")
        self.assertEqual(second["items"][0]["filename"], "video_149.mp4")
        self.assertEqual(third["items"][-1]["filename"], "video_000.mp4")
        self.assertTrue(first["items"][0]["has_metadata"])
        self.assertEqual(first["items"][0]["prompt"], "known prompt")
        self.assertFalse(third["has_more"])

    def test_ascending_order_starts_with_oldest_video(self) -> None:
        page = paginate_video_files(self.output_dir, self.works, offset=0, limit=100, order="asc")

        self.assertEqual(page["items"][0]["filename"], "video_000.mp4")
        self.assertEqual(page["items"][-1]["filename"], "video_099.mp4")
        self.assertTrue(page["has_more"])

    def test_invalid_pagination_values_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            paginate_video_files(self.output_dir, self.works, offset=-1)
        with self.assertRaises(ValueError):
            paginate_video_files(self.output_dir, self.works, limit=201)
        with self.assertRaises(ValueError):
            paginate_video_files(self.output_dir, self.works, order="newest")

    def test_video_count_is_not_limited_by_recent_work_metadata(self) -> None:
        self.assertEqual(count_video_files(self.output_dir), 250)
        self.assertEqual(count_video_files(self.output_dir / "missing"), 0)

    def test_pagination_sort_and_count_share_one_scan(self) -> None:
        with patch("app.library.os.scandir", wraps=os.scandir) as scan:
            paginate_video_files(self.output_dir, self.works, offset=0)
            paginate_video_files(self.output_dir, self.works, offset=100, order="asc")
            count_video_files(self.output_dir)
            self.assertEqual(scan.call_count, 1)
            invalidate_video_index(self.output_dir)
            count_video_files(self.output_dir)
            self.assertEqual(scan.call_count, 2)

    def test_external_add_delete_and_in_place_write_update_index(self) -> None:
        self.assertEqual(count_video_files(self.output_dir), 250)
        added = self.output_dir / "external.MP4"
        added.touch()
        self.assertEqual(count_video_files(self.output_dir), 251)
        added.unlink()
        self.assertEqual(count_video_files(self.output_dir), 250)
        changed = self.output_dir / "video_000.mp4"
        os.utime(changed, (self.base_time + 999, self.base_time + 999))
        with patch("app.library.time.monotonic", return_value=10**12):
            page = paginate_video_files(self.output_dir, self.works)
        self.assertEqual(page["items"][0]["filename"], changed.name)

    @patch("app.server.jobs.count_works", return_value=250)
    @patch("app.server.jobs.list_works", return_value=[{"id": "recent-work"}])
    def test_works_response_includes_full_video_count(self, _list_works, _count_works) -> None:
        response = works()

        self.assertEqual(response["items"], [{"id": "recent-work"}])
        self.assertEqual(response["total"], 250)


if __name__ == "__main__":
    unittest.main()
