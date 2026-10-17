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
from app.h3_workflow import build_prompt, sanitize_request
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
    def test_budget_applies_to_all_modes_without_changing_duration_seed_or_assets(self):
        for capacity in (16.0, None):
            for assets in ({}, {"first_frame": "first.png", "last_frame": "last.png"},
                           {"mode": "references", "reference_images": ["one.png"],
                            "reference_videos": ["ref.mp4"]}):
                with self.subTest(capacity=capacity, assets=assets):
                    m = manager()
                    req = request(**assets)
                    with patch("app.jobs.gpu_memory_total_gb", return_value=capacity), \
                            patch("app.jobs.acceleration_mode", return_value="sage_attention"), \
                            patch("app.jobs.nsfw_enabled", return_value=False):
                        job = m.create(vars(req))
                    graph = m._executor.submit.call_args.args[2]
                    self.assertEqual(job.resolution, "0.2MP 16:9 - 608x352")
                    self.assertEqual(job.requested_resolution, req.resolution)
                    self.assertIn("保留时长", job.resolution_adjustment)
                    self.assertEqual((job.duration, job.seed, job.steps), (13.7, 42, 20))
                    self.assertEqual(job.first_frame, req.first_frame)
                    self.assertEqual(job.reference_videos, req.reference_videos)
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
        self.assertEqual((job.acceleration_mode, job.steps), ("turbo_8step", 8))
        req = replace(request(duration=1), memory_chunk_rows=1024, steps=8)
        for mode in ("standard", "turbo_8step"):
            graph = build_prompt(req, acceleration_mode=mode, nsfw_enabled=True,
                                 nsfw_profile=NAUGHTYTIMES_STANDARD_PROFILE)
            validate_acceleration_prompt(graph, mode, nsfw_enabled=True,
                                         nsfw_profile=NAUGHTYTIMES_STANDARD_PROFILE)

    def test_non_depth_does_not_inherit_verified_depth_exemption(self):
        label = "0.8MP 16:9 - 1216x672"
        self.assertEqual(compatible_resolution(label, 6.04, 16, verified_depth=True), label)
        self.assertNotEqual(compatible_resolution(label, 6.04, 16), label)
        self.assertIn("9:16", compatible_resolution("0.4MP 9:16 - 480x864", 13.7, 16))
        self.assertEqual(compatible_resolution("Square 512x512", 15, 16), "0.2MP 1:1 - 448x448")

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

    def test_oom_fallback_records_real_output_specs_and_preserves_seed(self):
        req = replace(request(duration=1), memory_chunk_rows=256)
        m = self.run_job(req, [ComfyError("out of memory"), Path("video.mp4")])
        job = m._jobs["retry"]
        self.assertEqual(job.status, "done")
        self.assertNotEqual(job.resolution, req.resolution)
        graph = m._comfy.run_prompt.call_args_list[1].args[0]
        self.assertEqual(graph["15"]["inputs"]["noise_seed"], 42)
        self.assertEqual(graph["9"]["inputs"]["steps"], 20)
        self.assertEqual(m._library.add.call_args.args[0].resolution, job.resolution)

    def test_large_gpu_oom_switches_to_chunking_then_reduces_chunks(self):
        m = self.run_job(request(duration=1), [ComfyError("out of memory")]*2 + [Path("video.mp4")],
                         mode="sage_attention")
        self.assertEqual(m._jobs["retry"].status, "done")
        self.assertEqual(m._jobs["retry"].acceleration_mode, "standard")
        graph = m._comfy.run_prompt.call_args_list[2].args[0]
        self.assertEqual(graph["503"]["inputs"]["chunk_rows"], 512)

    def test_depth_resolution_retry_resizes_control_and_keeps_frame_count(self):
        req = replace(request(mode="references", duration=6.04, reference_images=["one.png"],
                              depth_control=True, control_video="depth.mp4"), memory_chunk_rows=256)
        m = self.run_job(req, [ComfyError("torch.OutOfMemoryError"), Path("video.mp4")])
        graph = m._comfy.run_prompt.call_args_list[1].args[0]
        self.assertEqual(m._jobs["retry"].status, "done")
        self.assertEqual(graph["362"]["inputs"]["width"], graph["104"]["inputs"]["width"])
        self.assertEqual(graph["362"]["inputs"]["height"], graph["104"]["inputs"]["height"])
        self.assertEqual(graph["502"]["inputs"]["control_video"], ["362", 0])
        self.assertEqual(graph["104"]["inputs"]["length"], 158)

    def test_persistent_oom_has_finite_exit_and_actionable_message(self):
        req = replace(request(resolution="0.3MP 16:9 - 736x416", duration=1), memory_chunk_rows=512)
        m = self.run_job(req, [ComfyError("out of memory")]*10)
        self.assertEqual(m._jobs["retry"].status, "error")
        self.assertEqual(m._comfy.run_prompt.call_count, 3)
        self.assertIn("请缩短视频", m._jobs["retry"].error)

    def test_other_errors_and_cancellation_do_not_retry(self):
        req = replace(request(duration=1), memory_chunk_rows=1024)
        m = self.run_job(req, [ComfyError("invalid model")])
        self.assertEqual(m._comfy.run_prompt.call_count, 1)
        m = self.run_job(req, [ComfyError("out of memory")], cancel_on_free=True)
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
