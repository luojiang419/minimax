import unittest
from unittest.mock import patch

from app.clone_worker import (
    QwenContextOverflow,
    context_error,
    plan_cloud_scene,
    scene_context_schedule,
)


class QwenSceneContextTests(unittest.TestCase):
    def setUp(self):
        self.task = {"scene_text": "场景图A是街道", "manual_prompt": "", "supplement": None}

    def test_selects_small_context_for_one_scene_image_and_larger_for_long_text(self):
        self.assertEqual(scene_context_schedule(self.task)[0], 4096)
        self.assertGreaterEqual(scene_context_schedule({**self.task, "manual_prompt": "人" * 5000})[0], 8192)

    def test_retries_only_context_overflow_and_records_actual_limit(self):
        ready = {"status": "ready", "qwen_context": {"prompt_tokens": 880, "completion_tokens": 183,
                                                    "total_tokens": 1063, "limit": 8192}}
        with patch("app.clone_worker._plan_cloud_scene_once", side_effect=[
            QwenContextOverflow("context size exceeded"), ready,
        ]) as planner:
            result = plan_cloud_scene(self.task, (4096, 8192))
        self.assertEqual([call.args[1] for call in planner.call_args_list], [4096, 8192])
        self.assertEqual(result["qwen_context"]["attempted_limits"], [4096, 8192])
        with patch("app.clone_worker._plan_cloud_scene_once", side_effect=RuntimeError("model missing")) as planner:
            with self.assertRaisesRegex(RuntimeError, "model missing"):
                plan_cloud_scene(self.task, (4096, 8192))
        self.assertEqual(planner.call_count, 1)
        with patch("app.clone_worker._plan_cloud_scene_once", side_effect=QwenContextOverflow("too many tokens")):
            with self.assertRaisesRegex(RuntimeError, "最大上下文 8192"):
                plan_cloud_scene(self.task, (4096, 8192))

    def test_context_error_classification(self):
        self.assertTrue(context_error('{"error":"request exceeds the available context size"}'))
        self.assertFalse(context_error("network unavailable"))
        self.assertFalse(context_error("CUDA out of memory"))


if __name__ == "__main__":
    unittest.main()
