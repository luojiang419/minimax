import unittest
from pathlib import Path
from threading import Lock
from unittest.mock import Mock, patch

from app.comfy_client import ComfyError
from app.h3_workflow import build_prompt, sanitize_request
from app.jobs import Job, JobManager


class H3OOMRetryTests(unittest.TestCase):
    def test_depth_job_keeps_twenty_steps_when_turbo_is_configured(self):
        manager = JobManager.__new__(JobManager)
        manager._lock = Lock()
        manager._jobs = {}
        manager._job_order = {}
        manager._next_order = 0
        manager._prompt_ids = {}
        manager._store = Mock()
        manager._executor = Mock()
        manager._comfy = Mock()
        manager._comfy.startup_status.return_value = {'restarting': False}
        with patch("app.jobs.acceleration_mode", return_value="turbo_8step_sage"), \
                patch("app.jobs.nsfw_enabled", return_value=False):
            job = manager.create({
                "mode": "references", "prompt": "One person",
                "resolution": "0.8MP 16:9 - 1216x672", "duration": 6.04,
                "steps": 20, "seed": 42, "reference_images": ["one.png"],
                "control_video": "depth.mp4", "depth_control": True,
            })
        graph = manager._executor.submit.call_args.args[2]
        self.assertEqual(job.acceleration_mode, "standard")
        self.assertEqual(job.steps, 20)
        self.assertEqual(graph["9"]["inputs"]["steps"], 20)
        self.assertEqual(graph["503"]["inputs"]["chunk_rows"], 1024)

    def test_depth_generation_retries_same_job_with_smaller_chunks(self):
        request = sanitize_request({
            "mode": "references", "prompt": "One person",
            "resolution": "0.6MP 16:9 - 1056x608", "duration": 6.04,
            "steps": 20, "seed": 42, "reference_images": ["one.png"],
            "control_video": "depth.mp4", "depth_control": True,
        })
        prompt = build_prompt(request, acceleration_mode="standard", nsfw_enabled=False)
        manager = JobManager.__new__(JobManager)
        manager._lock = Lock()
        manager._jobs = {"retry": Job(id="retry", acceleration_mode="standard")}
        manager._prompt_ids = {}
        manager._store = Mock()
        manager._library = Mock()
        manager._comfy = Mock()
        manager._comfy.run_prompt.side_effect = [
            ComfyError("torch.OutOfMemoryError: out of memory"),
            Path("video.mp4"),
        ]

        with patch("app.jobs.promote_generated_video", return_value=Path("video.mp4")):
            manager._run_locked("retry", prompt, request)

        self.assertEqual(manager._jobs["retry"].status, "done")
        self.assertEqual(manager._comfy.run_prompt.call_count, 2)
        manager._comfy.free_memory.assert_called_once()
        retried = manager._comfy.run_prompt.call_args_list[1].args[0]
        self.assertEqual(retried["503"]["inputs"]["chunk_rows"], 1024)
        self.assertEqual(retried["502"]["inputs"]["low_vram_chunk_rows"], 1024)
        self.assertEqual(retried["104"]["inputs"]["width"], 1056)
        self.assertEqual(retried["9"]["inputs"]["steps"], 20)
        self.assertEqual(retried["15"]["inputs"]["noise_seed"], 42)
        self.assertEqual(prompt["503"]["inputs"]["chunk_rows"], 2048)


if __name__ == "__main__":
    unittest.main()
