from __future__ import annotations

import json
import tempfile
import unittest
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import unquote

from app.job_store import JobStore
from app.jobs import Job, JobManager
from app.upscale_settings import save_upscale_settings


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

    def test_imported_video_history_recovers_only_saved_generation_times(self) -> None:
        root = Path(self.temp_dir.name)
        manager = self.manager()
        (root / 'config').mkdir()
        archive = root / 'config/remote-node-tasks.json'
        archive.write_text(json.dumps([{
            'kind': 'video', 'status': 'done', 'filename': 'node-copy.mp4',
            'localPath': str(root / 'node-copy.mp4'), 'elapsed_seconds': 18.5,
        }]), encoding='utf-8')
        manager._store.save({'id': 'original', 'status': 'done', 'output': '/outputs/local copy.mp4',
                             'started_at': 120, 'completed_at': 160})
        filenames = {'local copy.mp4': 'local%20copy.mp4', 'node-copy.mp4': 'node-copy.mp4', 'unknown.mp4': 'unknown.mp4'}
        for filename in filenames:
            (root / filename).touch()
        manager._store.import_completed([
            {'id': f'file:{filename}', 'output': f'/outputs/{encoded}'} for filename, encoded in filenames.items()
        ])

        with patch('app.jobs.WEB_OUTPUT_DIR', root):
            history = manager.list_job_history()['items']
        elapsed = {item['id']: item['elapsed_seconds'] for item in history if item['id'].startswith('file:')}
        self.assertEqual(elapsed, {'file:local copy.mp4': 40, 'file:node-copy.mp4': 18.5, 'file:unknown.mp4': None})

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
        self.assertEqual(manager.get(job.id).status, "canceled")

    def test_cancel_after_backend_completion_preserves_video(self) -> None:
        manager = JobManager(store=JobStore(self.database), library=FakeLibrary(), migrate_legacy=False)
        self.managers.append(manager)
        directory = Path(self.temp_dir.name)
        with patch.object(manager._executor, "submit") as submit:
            job = manager.create(REQUEST)

        def run_prompt(*_args, **kwargs):
            kwargs["on_submitted"]("finished-prompt")
            with patch.object(manager._comfy, "cancel_prompt", return_value=False):
                self.assertEqual(manager.cancel(job.id).status, "running")
            output = directory / "finished-prompt.mp4"
            output.write_bytes(b"video")
            return output

        with patch("app.jobs.WEB_OUTPUT_DIR", directory), patch.object(manager._comfy, "run_prompt", side_effect=run_prompt):
            run, *args = submit.call_args.args
            run(*args)
        saved = manager.get(job.id)
        self.assertEqual(saved.status, "done")
        self.assertTrue((directory / Path(saved.output).name).is_file())
        self.assertEqual(manager._library.items[0]["id"], job.id)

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
        self.assertRegex(stored["output"], r"^/outputs/H3-\d{8}-\d{6}-\d{3,}\.mp4$")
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

    def test_completed_generation_queues_automatic_upscale_outside_gpu_slot(self) -> None:
        root = Path(self.temp_dir.name)
        output_dir = root / 'outputs/web'
        output_dir.mkdir(parents=True)
        locked = False
        submitted = []
        worker = Future()

        @contextmanager
        def gpu_slot(*args, **kwargs):
            nonlocal locked
            locked = True
            try:
                yield
            finally:
                locked = False

        def enqueue(filename, settings):
            self.assertFalse(locked)
            self.assertEqual(settings['engine'], 'realesrgan')
            self.assertTrue(settings['auto_upscale'])
            self.assertEqual((output_dir / filename).read_bytes(), b'original-video')
            self.assertEqual(JobStore(self.database).get(job.id)['upscale'], {'status': 'running'})
            submitted.append(filename)
            return worker

        save_upscale_settings({'engine': 'realesrgan', 'auto_upscale': True}, root)
        manager = JobManager(store=JobStore(self.database), library=FakeLibrary(), migrate_legacy=False, queue_upscale=enqueue)
        self.managers.append(manager)
        with patch.object(manager._executor, 'submit') as submit:
            job = manager.create(REQUEST)
        source = root / 'generated.mp4'
        source.write_bytes(b'original-video')
        with patch.object(manager._comfy, 'run_prompt', return_value=source), \
                patch('app.jobs.WEB_OUTPUT_DIR', output_dir), patch('app.jobs.video_gpu_slot', gpu_slot), \
                patch('app.jobs.release_image_models'):
            target, *args = submit.call_args.args
            target(*args)
            self.assertEqual(manager.get(job.id).status, 'done')
            self.assertEqual(submitted, [Path(job.output).name])
            enhanced = output_dir / '自动超分.mp4'
            enhanced.write_bytes(b'upscaled-video')
            worker.set_result(enhanced)
            record = self.manager().list_job_history()['items'][0]
            self.assertEqual(record['upscale']['status'], 'done')
            self.assertEqual(unquote(record['upscale']['output']), '/outputs/自动超分.mp4')
            self.assertEqual((output_dir / submitted[0]).read_bytes(), b'original-video')
            enhanced.unlink()
            self.assertIsNone(manager.list_job_history()['items'][0]['upscale'])

    def test_history_finds_saved_manual_upscale_without_an_active_receipt(self) -> None:
        output_dir = Path(self.temp_dir.name)
        (output_dir / '原片.mp4').write_bytes(b'original')
        (output_dir / '原片-2x.partial.mp4').write_bytes(b'incomplete')
        JobStore(self.database).import_completed([
            {'id': 'original', 'output': '/outputs/原片.mp4'},
        ])
        with patch('app.jobs.WEB_OUTPUT_DIR', output_dir):
            self.assertIsNone(self.manager().list_job_history()['items'][0]['upscale'])
            (output_dir / '原片-dlss5-4x.mp4').write_bytes(b'upscaled')
            history = self.manager().list_job_history()
        self.assertEqual(history['total'], 1)
        self.assertEqual(history['items'][0]['upscale']['status'], 'done')
        self.assertEqual(unquote(history['items'][0]['upscale']['output']), '/outputs/原片-dlss5-4x.mp4')

    def test_disabled_done_and_failed_generations_do_not_enqueue_auto_upscale(self) -> None:
        root = Path(self.temp_dir.name)
        enqueue = Mock()
        manager = JobManager(store=JobStore(self.database), library=FakeLibrary(), migrate_legacy=False, queue_upscale=enqueue)
        self.managers.append(manager)
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                save_upscale_settings({'auto_upscale': enabled}, root)
                with patch.object(manager._executor, 'submit') as submit:
                    job = manager.create(REQUEST)
                source = root / 'generated.mp4'
                source.write_bytes(b'original-video')
                with patch.object(manager._comfy, 'run_prompt', return_value=source,
                                  side_effect=RuntimeError('生成测试错误') if enabled else None), \
                        patch('app.jobs.WEB_OUTPUT_DIR', root), patch('app.jobs.release_image_models'):
                    target, *args = submit.call_args.args
                    target(*args)
                self.assertEqual(manager.get(job.id).status, 'error' if enabled else 'done')
                self.assertIsNone(manager.get(job.id).upscale)
        enqueue.assert_not_called()

    def test_upscale_failure_and_interruption_keep_original_job_completed(self) -> None:
        worker = Future()
        manager = JobManager(store=JobStore(self.database), library=FakeLibrary(), migrate_legacy=False,
                             queue_upscale=lambda *_: worker)
        self.managers.append(manager)
        with patch.object(manager._executor, 'submit'):
            job = manager.create(REQUEST)
        manager._update(job.id, status='done', output='/outputs/original.mp4', upscale={'status': 'running'})
        manager._enqueue_completed_upscale(job.id, {'engine': 'realesrgan'})
        worker.set_exception(RuntimeError('超分测试错误'))
        self.assertEqual(manager.get(job.id).upscale, {'status': 'failed', 'error': '超分测试错误'})
        manager._update(job.id, upscale={'status': 'running'})
        restored = self.manager().get(job.id)
        self.assertEqual(restored.status, 'done')
        self.assertEqual(restored.output, '/outputs/original.mp4')
        self.assertEqual(restored.upscale['status'], 'failed')
        self.assertIn('可手动重试', restored.upscale['error'])


if __name__ == "__main__":
    unittest.main()
