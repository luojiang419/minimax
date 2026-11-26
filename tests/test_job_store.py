from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

from app.job_store import JobStore


def sample_job(job_id: str = "job-1", **overrides) -> dict:
    job = {
        "id": job_id,
        "status": "queued",
        "message": "等待开始",
        "created_at": 100.0,
        "started_at": None,
        "updated_at": 100.0,
        "output": None,
        "error": None,
        "completed_at": None,
        "elapsed_seconds": None,
        "mode": "keyframes",
        "prompt": "test prompt",
        "resolution": "0.2MP 16:9 - 608x352",
        "duration": 2.0,
        "steps": 12,
        "seed": 123,
        "first_frame": None,
        "last_frame": None,
        "reference_images": [],
        "reference_videos": [],
    }
    job.update(overrides)
    return job


class JobStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "jobs.sqlite3"
        self.store = JobStore(self.database)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_job_survives_store_recreation(self) -> None:
        self.store.save(sample_job(reference_images=["h3_refs/one.png"],
                                   user_brief="图1的人走到窗边",
                                   control_strength=1.5,
                                   prompt_plan={"asset_roles": [{"tag": "<Picture 1>", "role": "identity"}]}))

        restored = JobStore(self.database).get("job-1")

        self.assertIsNotNone(restored)
        self.assertEqual(restored["id"], "job-1")
        self.assertEqual(restored["reference_images"], ["h3_refs/one.png"])
        self.assertEqual(restored["user_brief"], "图1的人走到窗边")
        self.assertEqual(restored["control_strength"], 1.5)
        self.assertEqual(restored["prompt_plan"]["asset_roles"][0]["tag"], "<Picture 1>")

    def test_original_brief_remains_searchable_after_prompt_compilation(self) -> None:
        self.store.save(sample_job(status="done", output="/outputs/compiled.mp4",
                                   prompt="[Shot 1] A woman walks to the window.",
                                   user_brief="图1的人走到窗边"))
        self.assertEqual(self.store.matching_outputs("走到窗边"), {"/outputs/compiled.mp4"})

    def test_newer_updates_win_and_older_updates_are_ignored(self) -> None:
        self.store.save(sample_job(status="running", updated_at=200.0))
        self.store.save(sample_job(status="queued", updated_at=150.0))

        restored = self.store.get("job-1")

        self.assertEqual(restored["status"], "running")
        self.assertEqual(restored["updated_at"], 200.0)

    def test_history_pagination_and_status_filter(self) -> None:
        self.store.save(sample_job("job-1", created_at=100.0, updated_at=100.0))
        self.store.save(sample_job("job-2", status="done", created_at=200.0, updated_at=200.0))
        self.store.save(sample_job("job-3", status="done", created_at=300.0, updated_at=300.0))

        page = self.store.list(offset=0, limit=1, status="done")

        self.assertEqual(page["total"], 2)
        self.assertEqual(page["items"][0]["id"], "job-3")
        self.assertTrue(page["has_more"])

    def test_import_completed_does_not_overwrite_existing_job(self) -> None:
        self.store.save(sample_job(status="error", updated_at=500.0))

        imported = self.store.import_completed([
            {
                "id": "job-1",
                "output": "/outputs/video.mp4",
                "created_at": 100.0,
                "completed_at": 200.0,
            },
            {
                "id": "legacy-job",
                "output": "/outputs/legacy.mp4",
                "created_at": 50.0,
            },
        ])

        self.assertEqual(imported, 1)
        self.assertEqual(self.store.get("job-1")["status"], "error")
        self.assertEqual(self.store.get("legacy-job")["status"], "done")

    def test_incomplete_jobs_become_queryable_errors_after_restart(self) -> None:
        self.store.save(sample_job("queued-job"))
        self.store.save(sample_job("running-job", status="running", started_at=90.0))
        self.store.save(sample_job("done-job", status="done"))

        changed = self.store.fail_incomplete()

        self.assertEqual(changed, 2)
        self.assertEqual(self.store.get("queued-job")["status"], "error")
        self.assertIn("服务重启", self.store.get("running-job")["message"])
        self.assertEqual(self.store.get("done-job")["status"], "done")

    def test_clear_failed_can_include_selected_missing_outputs(self) -> None:
        self.store.save(sample_job("present", status="done", output="/outputs/present.mp4"))
        self.store.save(sample_job("missing", status="done", output="/outputs/missing.mp4"))
        self.store.save(sample_job("queued"))

        deleted = self.store.clear_failed(["missing"])

        self.assertEqual(deleted, ["missing"])
        self.assertIsNotNone(self.store.get("present"))
        self.assertIsNotNone(self.store.get("queued"))

    def test_invalid_history_parameters_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.store.list(offset=-1)
        with self.assertRaises(ValueError):
            self.store.list(limit=101)
        with self.assertRaises(ValueError):
            self.store.list(status="unknown")

    def test_legacy_import_keeps_originals_and_skips_upscale_files(self) -> None:
        original = {"id": "original", "output": "/outputs/原片.mp4", "steps": 20}
        variants = [
            {"id": f"file:variant-{i}", "output": "/outputs/" + quote("原片" + suffix)}
            for i, suffix in enumerate(("-dlss5-4x.mp4", "-dlss-1.5x.mp4", "-2x.mp4",
                                        "-topaz-prob-4-2x.mp4", "-vosr2-2x.mp4", "-seedvr2-2x.mp4"))
        ]
        variants.append({"id": "flagged", "output": "/outputs/custom.mp4", "isUpscaleVariant": True})
        self.assertEqual(self.store.import_completed([original, *variants]), 1)
        self.assertEqual(self.store.import_completed([original, *variants]), 0)
        self.assertEqual(self.store.list()["total"], 1)
        self.assertEqual(self.store.get("original")["steps"], 20)

    def test_existing_legacy_upscales_do_not_consume_history_pages(self) -> None:
        for i, output in enumerate(("/outputs/原片-dlss5-4x.mp4", "/outputs/" + quote("原片-topaz-prob-4-2x.mp4"))):
            self.store.save(sample_job(f"file:derived-{i}", status="done", output=output,
                                       created_at=400 + i), source="legacy")
        self.store.save(sample_job("file:original.mp4", status="done", output="/outputs/original.mp4",
                                   created_at=100), source="legacy")
        # 真实任务即使文件名带后缀也不能按文件迁移记录排除。
        self.store.save(sample_job("real-job", status="done", output="/outputs/real-2x.mp4", created_at=200))
        self.store.save(sample_job("active", created_at=300))
        first = self.store.list(limit=1)
        self.assertEqual(first["total"], 3)
        self.assertEqual(first["items"][0]["id"], "active")
        self.assertTrue(first["has_more"])
        second = self.store.list(offset=first["next_offset"], limit=1)
        self.assertEqual(second["items"][0]["id"], "real-job")
        completed = self.store.list(status="done", order="asc")
        self.assertEqual(completed["total"], 2)
        self.assertEqual([row["id"] for row in completed["items"]], ["file:original.mp4", "real-job"])
        # 只调整展示，不删除旧记录。
        self.assertIsNotNone(self.store.get("file:derived-0"))


if __name__ == "__main__":
    unittest.main()
