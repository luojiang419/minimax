import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Lock
from unittest.mock import Mock, patch

from app.acceleration import validate_acceleration_prompt
from app.comfy_client import ComfyError
from app.config import NAUGHTYTIMES_STANDARD_PROFILE
from app.h3_memory import compatible_resolution
from app.h3_workflow import RESOLUTION_PRESETS, build_prompt, sanitize_request
from app.job_store import JobStore
from app.jobs import Job, JobManager


def request(**changes):
    return sanitize_request({
        "mode": "keyframes", "prompt": "A paper boat floats on calm water.",
        "resolution": "0.8MP 16:9 - 1216x672", "duration": 13.7,
        "steps": 20, "seed": 42, **changes,
    })


def manager():
    result = JobManager.__new__(JobManager)
    result._lock = Lock()
    result._jobs = {}
    result._job_order = {}
    result._next_order = 0
    result._prompt_ids = {}
    result._store = Mock()
    result._executor = Mock()
    result._library = Mock()
    result._comfy = Mock()
    result._comfy.probe.return_value = {"ready": False}
    return result


class WorkbenchMemoryTests(unittest.TestCase):
    def test_low_vram_keeps_selected_specs_and_assets_in_all_modes(self):
        for capacity in (8.0, 16.0, None):
            for assets in ({}, {"first_frame": "first.png", "last_frame": "last.png"},
                           {"mode": "references", "reference_images": ["one.png"],
                            "reference_videos": ["ref.mp4"]}):
                with self.subTest(capacity=capacity, assets=assets):
                    m = manager()
                    req = request(**assets)
                    with patch("app.jobs.gpu_memory_total_gb", return_value=capacity), \
                            patch("app.jobs.acceleration_mode", return_value="sage_attention"), \
                            patch("app.jobs.nsfw_enabled", return_value=False), \
                            patch("app.h3_auto_acceleration.ensure_policy", return_value={'automatic': False}):
                        job = m.create({**vars(req), 'workflow_id': '__legacy__'})
                    graph = m._executor.submit.call_args.args[2]
                    self.assertEqual(job.resolution, req.resolution)
                    self.assertEqual(job.requested_resolution, req.resolution)
                    self.assertEqual(job.resolution_adjustment, "")
                    self.assertEqual((job.duration, job.seed, job.steps), (13.7, 42, 20))
                    self.assertEqual(job.first_frame, req.first_frame)
                    self.assertEqual(job.reference_videos, req.reference_videos)
                    if capacity == 16.0 and not req.reference_videos:
                        self.assertEqual(job.acceleration_mode, "sage_attention")
                        self.assertNotIn("503", graph)
                    else:
                        self.assertEqual(graph["16"]["inputs"]["model"], ["504", 0])
                        self.assertEqual(graph["503"]["inputs"]["qkv_streaming_mode"], "Forced")

    def test_large_gpu_keeps_selected_resolution_and_acceleration(self):
        m = manager()
        with patch("app.jobs.gpu_memory_total_gb", return_value=48), \
                patch("app.jobs.acceleration_mode", return_value="sage_attention"), \
                patch("app.jobs.nsfw_enabled", return_value=False):
            job = m.create(vars(request()))
        self.assertEqual(job.resolution, request().resolution)
        self.assertEqual(job.acceleration_mode, "sage_attention")
        self.assertNotIn("503", m._executor.submit.call_args.args[2])

    def test_turbo_and_nsfw_connections_survive_memory_wrappers(self):
        m = manager()
        with patch("app.jobs.gpu_memory_total_gb", return_value=16), \
                patch("app.jobs.acceleration_mode", return_value="turbo_8step_sage"), \
                patch("app.jobs.nsfw_enabled", return_value=False):
            job = m.create(vars(request()))
        self.assertEqual((job.acceleration_mode, job.steps), ("turbo_8step_sage", 8))
        self.assertNotIn("503", m._executor.submit.call_args.args[2])
        req = replace(request(duration=1), memory_chunk_rows=1024, steps=8)
        for mode in ("standard", "turbo_8step"):
            graph = build_prompt(req, acceleration_mode=mode, nsfw_enabled=True,
                                 nsfw_profile=NAUGHTYTIMES_STANDARD_PROFILE)
            validate_acceleration_prompt(graph, mode, nsfw_enabled=True,
                                         nsfw_profile=NAUGHTYTIMES_STANDARD_PROFILE)

    def test_memory_policy_keeps_every_preset_including_portrait_and_square(self):
        for label in RESOLUTION_PRESETS:
            for capacity in (8, 16, 48, None):
                for depth in (False, True):
                    with self.subTest(label=label, capacity=capacity, depth=depth):
                        self.assertEqual(compatible_resolution(label, 15, capacity, verified_depth=depth), label)

    def test_recent_ten_second_portrait_request_reaches_backend_at_08mp(self):
        m = manager()
        req = request(mode="references", resolution="0.8MP 9:16 - 672x1216",
                      duration=10, steps=50, reference_images=["one.png"])
        with patch("app.jobs.gpu_memory_total_gb", return_value=16), \
                patch("app.jobs.acceleration_mode", return_value="standard"), \
                patch("app.jobs.nsfw_enabled", return_value=False):
            job = m.create(vars(req))
        graph = m._executor.submit.call_args.args[2]
        self.assertEqual(job.resolution, req.resolution)
        self.assertEqual(job.resolution_adjustment, "")
        self.assertEqual((graph["104"]["inputs"]["width"], graph["104"]["inputs"]["height"]), (672, 1216))
        self.assertEqual(graph["104"]["inputs"]["length"], 243)
        self.assertEqual(graph["9"]["inputs"]["steps"], 50)

    def run_job(self, req, failures, mode="standard", cancel_on_free=False):
        m = manager()
        m._jobs["retry"] = Job(id="retry", resolution=req.resolution,
                               requested_resolution=req.resolution, acceleration_mode=mode)
        m._comfy.run_prompt.side_effect = failures
        if cancel_on_free:
            m._comfy.free_memory.side_effect = lambda: setattr(m._jobs["retry"], "status", "canceled")
        graph = build_prompt(req, acceleration_mode=mode, nsfw_enabled=False)
        with patch("app.jobs.promote_generated_video", return_value=Path("video.mp4")):
            m._run_locked("retry", graph, req)
        return m

    def test_oom_never_resubmits_or_changes_chunks_acceleration_and_specs(self):
        for rows, mode in ((0, "sage_attention"), (512, "standard"), (2048, "turbo_8step")):
            with self.subTest(rows=rows, mode=mode):
                req = replace(request(duration=1, steps=8 if mode.startswith("turbo") else 20), memory_chunk_rows=rows)
                m = self.run_job(req, [ComfyError("out of memory"), Path("video.mp4")], mode=mode)
                job = m._jobs["retry"]
                self.assertEqual(job.status, "error")
                self.assertEqual(m._comfy.run_prompt.call_count, 1)
                self.assertEqual(job.resolution, req.resolution)
                self.assertEqual(job.resolution_adjustment, "")
                self.assertEqual(job.acceleration_mode, mode)
                graph = m._comfy.run_prompt.call_args.args[0]
                self.assertEqual(graph["15"]["inputs"]["noise_seed"], 42)
                self.assertEqual(graph["9"]["inputs"]["steps"], req.steps)
                if rows:
                    self.assertEqual(graph["503"]["inputs"]["chunk_rows"], rows)
                else:
                    self.assertNotIn("503", graph)
                self.assertIn("未自动降档或重试", job.error)
                m._library.add.assert_not_called()

    def test_depth_oom_preserves_control_resolution_and_frame_count(self):
        req = replace(request(mode="references", duration=6.04, reference_images=["one.png"],
                              depth_control=True, control_video="depth.mp4"), memory_chunk_rows=512)
        m = self.run_job(req, [ComfyError("torch.OutOfMemoryError"), Path("video.mp4")])
        self.assertEqual(m._comfy.run_prompt.call_count, 1)
        self.assertEqual(m._jobs["retry"].status, "error")
        graph = m._comfy.run_prompt.call_args.args[0]
        self.assertEqual((graph["104"]["inputs"]["width"], graph["104"]["inputs"]["height"]), (1216, 672))
        self.assertEqual(graph["362"]["inputs"]["width"], graph["104"]["inputs"]["width"])
        self.assertEqual(graph["362"]["inputs"]["height"], graph["104"]["inputs"]["height"])
        self.assertEqual(graph["104"]["inputs"]["length"], 158)
        m._library.add.assert_not_called()

    def test_portrait_oom_submits_exactly_one_full_resolution_workflow(self):
        req = replace(request(mode="references", resolution="0.8MP 9:16 - 672x1216",
                              duration=10, steps=50, reference_images=["one.png"]), memory_chunk_rows=2048)
        m = self.run_job(req, [ComfyError("out of memory")] * 8)
        self.assertEqual(m._jobs["retry"].status, "error")
        self.assertEqual(m._comfy.run_prompt.call_count, 1)
        graph = m._comfy.run_prompt.call_args.args[0]
        self.assertEqual((graph["104"]["inputs"]["width"], graph["104"]["inputs"]["height"]), (672, 1216))
        self.assertEqual(graph["104"]["inputs"]["length"], 243)
        self.assertEqual(graph["15"]["inputs"]["noise_seed"], 42)
        m._library.add.assert_not_called()

    def test_other_errors_and_cancellation_do_not_retry(self):
        req = replace(request(duration=1), memory_chunk_rows=1024)
        m = self.run_job(req, [ComfyError("invalid model")])
        self.assertEqual(m._comfy.run_prompt.call_count, 1)
        m = manager()
        m._jobs["retry"] = Job(id="retry", resolution=req.resolution)

        def canceled(*_args, **_kwargs):
            m._jobs["retry"].status = "canceled"
            raise ComfyError("out of memory")

        m._comfy.run_prompt.side_effect = canceled
        m._run_locked("retry", build_prompt(req, acceleration_mode="standard", nsfw_enabled=False), req)
        self.assertEqual(m._comfy.run_prompt.call_count, 1)
        self.assertEqual(m._jobs["retry"].status, "canceled")

    def test_resolution_adjustment_survives_database_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "jobs.sqlite3"
            store = JobStore(path)
            store.save(vars(Job(id="memory", resolution="small", requested_resolution="large",
                                resolution_adjustment="显存保护：保留时长")))
            restored = JobStore(path).get("memory")
            self.assertEqual(restored["resolution"], "small")
            self.assertEqual(restored["requested_resolution"], "large")
            self.assertIn("保留时长", restored["resolution_adjustment"])

    def test_existing_database_migration_keeps_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "jobs.sqlite3"
            JobStore(path).save(vars(Job(id="existing", resolution="original")))
            with closing(sqlite3.connect(path)) as connection:
                connection.execute("ALTER TABLE jobs DROP COLUMN requested_resolution")
                connection.execute("ALTER TABLE jobs DROP COLUMN resolution_adjustment")
                connection.commit()
            restored = JobStore(path).get("existing")
            self.assertEqual(restored["resolution"], "original")
            self.assertEqual(restored["requested_resolution"], "")
            self.assertEqual(restored["resolution_adjustment"], "")


if __name__ == "__main__":
    unittest.main()
