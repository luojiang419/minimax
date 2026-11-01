from __future__ import annotations

import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from app.job_store import JobStore
from app.jobs import Job, JobManager


REQUEST = {
    "mode": "keyframes",
    "prompt": "A bird flies over a quiet lake.",
    "resolution": "0.2MP 16:9 - 608x352",
    "duration": 2,
    "steps": 12,
    "seed": 123,
}


class FakeLibrary:
    def __init__(self, items: list[dict] | None = None) -> None:
        self.items = items or []

    def list_videos(self, offset: int, limit: int, order: str) -> dict:
        ordered = self.items if order == "asc" else list(reversed(self.items))
        page = ordered[offset:offset + limit]
        next_offset = offset + len(page)
        return {
            "items": page,
            "total": len(ordered),
            "offset": offset,
            "limit": limit,
            "next_offset": next_offset,
            "has_more": next_offset < len(ordered),
            "order": order,
        }

    def add(self, item) -> None:
        self.items.insert(0, asdict(item))


class JobPersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        cache_setting = patch("app.jobs.free_gpu_cache_after_task", return_value=False)
        cache_setting.start()
        self.addCleanup(cache_setting.stop)
        self.temp_dir = tempfile.TemporaryDirectory()
        workflow_root = patch('app.jobs.ROOT_DIR', Path(self.temp_dir.name))
        workflow_root.start()
        self.addCleanup(workflow_root.stop)
        output_setting = patch("app.config.OUTPUT_DIR", Path(self.temp_dir.name))
        output_setting.start()
        self.addCleanup(output_setting.stop)
        self.database = Path(self.temp_dir.name) / "jobs.sqlite3"
        self.managers: list[JobManager] = []

    def tearDown(self) -> None:
        for manager in self.managers:
            manager._executor.shutdown(wait=False, cancel_futures=True)
        self.temp_dir.cleanup()

    def manager(self) -> JobManager:
        manager = JobManager(store=JobStore(self.database), migrate_legacy=False)
        self.managers.append(manager)
        return manager

    def test_created_job_is_written_before_background_submission(self) -> None:
        manager = self.manager()
        with patch.object(manager._executor, "submit") as submit:
            job = manager.create(REQUEST)

        stored = JobStore(self.database).get(job.id)
        self.assertEqual(stored["status"], "queued")
        self.assertEqual(stored["prompt"], REQUEST["prompt"])
        submit.assert_called_once()

    def test_restart_can_query_job_and_marks_unfinished_task_as_error(self) -> None:
        manager = self.manager()
        with patch.object(manager._executor, "submit"):
            job = manager.create(REQUEST)

        restarted = self.manager()
        restored = restarted.get(job.id)

        self.assertEqual(restored.id, job.id)
        self.assertEqual(restored.status, "error")
        self.assertIn("服务重启", restored.message)

    def test_status_updates_and_reference_lists_survive_restart(self) -> None:
        manager = self.manager()
        request = {**REQUEST, "first_frame": "h3_refs/first.png"}
        with patch.object(manager._executor, "submit"):
            job = manager.create(request)
        manager._update(
            job.id,
            status="done",
            message="生成完成",
            output="/outputs/result.mp4",
            completed_at=300.0,
            elapsed_seconds=120.0,
        )

        restored = self.manager().get(job.id)

        self.assertEqual(restored.status, "done")
        self.assertEqual(restored.output, "/outputs/result.mp4")
        self.assertEqual(restored.first_frame, "h3_refs/first.png")

    def test_history_reports_whether_completed_output_still_exists(self) -> None:
        manager = self.manager()
        output_dir = Path(self.temp_dir.name) / "web"
        output_dir.mkdir()
        manager._store.save(asdict(Job(id="present", status="done", output="/outputs/present.mp4")))
        manager._store.save(asdict(Job(id="missing", status="done", output="/outputs/missing.mp4")))
        (output_dir / "present.mp4").write_bytes(b"video")

        with patch("app.jobs.WEB_OUTPUT_DIR", output_dir):
            history = manager.list_job_history(limit=100)

        availability = {item["id"]: item["output_available"] for item in history["items"]}
        self.assertEqual(availability, {"present": True, "missing": False})

    def test_cancel_status_is_persisted(self) -> None:
        manager = self.manager()
        with patch.object(manager._executor, "submit"):
            job = manager.create(REQUEST)

        manager.cancel(job.id)
        restored = JobStore(self.database).get(job.id)

        self.assertEqual(restored["status"], "canceled")
        self.assertIsNotNone(restored["completed_at"])

    def test_cancel_running_job_cancels_its_comfy_prompt(self) -> None:
        manager = self.manager()
        with patch.object(manager._executor, "submit"):
            job = manager.create(REQUEST)
        manager._update(job.id, status="running", started_at=100.0)
        manager._on_prompt_submitted(job.id, "comfy-prompt")

        with patch.object(manager._comfy, "cancel_prompt", return_value=True) as cancel_prompt:
            manager.cancel(job.id)

        cancel_prompt.assert_called_once_with("comfy-prompt")

    def test_prompt_submitted_after_cancel_is_immediately_stopped(self) -> None:
        manager = self.manager()
        with patch.object(manager._executor, "submit"):
            job = manager.create(REQUEST)
        manager.cancel(job.id)

        with patch.object(manager._comfy, "cancel_prompt", return_value=True) as cancel_prompt:
            manager._on_prompt_submitted(job.id, "late-comfy-prompt")

        cancel_prompt.assert_called_once_with("late-comfy-prompt")
        self.assertEqual(manager.get(job.id).status, "canceled")

    def test_running_job_reports_generation_after_comfy_accepts_prompt(self) -> None:
        manager = JobManager(
            store=JobStore(self.database),
            library=FakeLibrary(),
            migrate_legacy=False,
        )
        self.managers.append(manager)
        with patch.object(manager._executor, "submit") as submit:
            job = manager.create(REQUEST)

        def run_prompt(*_args, **kwargs):
            kwargs["on_submitted"]("accepted-prompt")
            self.assertEqual(manager.get(job.id).message, "H3 已接收任务，正在生成视频")
            output = Path(self.temp_dir.name) / "result.mp4"
            output.touch()
            return output

        args = submit.call_args.args
        with patch.object(manager._comfy, "run_prompt", side_effect=run_prompt), \
                patch("app.jobs.WEB_OUTPUT_DIR", Path(self.temp_dir.name)), \
                patch("app.process_lock.InterProcessLock"):
            args[0](*args[1:])

        stored = JobStore(self.database).get(job.id)
        self.assertEqual(stored["message"], "生成完成")
        self.assertEqual(stored["status"], "done")
        self.assertRegex(stored["output"], r"^/outputs/本地H3-\d{3,}-LWai-\d{8}-\d{6}\.mp4$")
        self.assertTrue((Path(self.temp_dir.name) / stored["output"].split("/")[-1]).is_file())

    def test_legacy_metadata_and_orphan_video_ids_are_migrated_once(self) -> None:
        library = FakeLibrary([
            {
                "id": "original-job-id",
                "output": "/outputs/recent.mp4",
                "filename": "recent.mp4",
                "prompt": "recent prompt",
                "created_at": 100.0,
                "completed_at": 200.0,
            },
            {
                "id": "file:old.mp4",
                "output": "/outputs/old.mp4",
                "filename": "old.mp4",
                "created_at": 50.0,
                "has_metadata": False,
            },
        ])

        first = JobManager(store=JobStore(self.database), library=library)
        second = JobManager(store=JobStore(self.database), library=library)
        self.managers.extend([first, second])

        history = JobStore(self.database).list(limit=100)
        self.assertEqual(history["total"], 2)
        self.assertEqual(JobStore(self.database).get("original-job-id")["prompt"], "recent prompt")
        self.assertEqual(JobStore(self.database).get("file:old.mp4")["status"], "done")


if __name__ == "__main__":
    unittest.main()
