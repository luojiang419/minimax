from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.clone_center import (
    CloneManager,
    prompt_for,
    validate_interval,
    validate_supplement,
    validate_supplement_plan,
)


class CloneContractTests(unittest.TestCase):
    def test_h3_reference_and_keyframe_modes_use_different_checkpoints(self):
        from app.config import DIFFUSION_MODEL, REFERENCE_DIFFUSION_MODEL
        from app.h3_workflow import build_prompt, sanitize_request

        base = {"prompt": "A person moves naturally.", "steps": 12}
        reference = build_prompt(
            sanitize_request(
                {**base, "mode": "references", "reference_images": ["ref.png"]}
            ),
            acceleration_mode="standard",
            nsfw_enabled=False,
        )
        keyframe = build_prompt(
            sanitize_request(base), acceleration_mode="standard", nsfw_enabled=False
        )
        self.assertEqual(
            reference["6"]["inputs"]["unet_name"], REFERENCE_DIFFUSION_MODEL
        )
        self.assertEqual(keyframe["6"]["inputs"]["unet_name"], DIFFUSION_MODEL)
        self.assertEqual(reference["9"]["inputs"]["scheduler"], "simple")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.manager = CloneManager(Mock(), lambda x: x, root=self.root)
        self.depth = "a" * 32
        self.analysis = "b" * 32
        self.asset = "c" * 32
        self.manager.folder(self.asset).mkdir()
        (self.manager.folder(self.asset) / "asset.json").write_text(
            json.dumps({"id": self.asset, "kind": "image", "file": "image.png"})
        )
        self.manager.tasks[self.depth] = {
            "id": self.depth,
            "kind": "depth",
            "status": "done",
            "request": {"depth_mode": "portrait"},
            "result": {"duration": 2},
        }
        self.manager.tasks[self.analysis] = {
            "id": self.analysis,
            "kind": "analyze",
            "status": "done",
            "request": {"depth_id": self.depth},
            "result": {"frames": []},
        }
        self.payload = {
            "depth_id": self.depth,
            "people": [{"track_id": 1, "position": "left", "images": [self.asset]}],
            "upscale": False,
        }

    def tearDown(self):
        self.manager.executor.shutdown(wait=True, cancel_futures=True)
        self.temp.cleanup()

    def test_interval_rejects_nonfinite_and_out_of_source(self):
        for start, end in [
            (0, 1.9),
            (0, 15.1),
            (-1, 3),
            (float("nan"), 4),
            (0, float("inf")),
            (8, 11),
        ]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                validate_interval(start, end, 10)
        self.assertEqual(validate_interval(1, 3, 10), (1.0, 3.0))

    def test_multiple_images_map_to_one_subject_without_number_gaps(self):
        p = [
            {"position": "left", "images": ["a", "b"], "track_id": 3},
            {"position": "right", "images": ["c"], "track_id": 5},
        ]
        result = prompt_for(
            p,
            2,
            "professional",
            [{"time": 1, "people": [{"id": 5, "action": "raises a hand"}]}],
        )
        self.assertIn("<Picture 1>, <Picture 2>", result)
        self.assertIn("<Picture 3>", result)
        self.assertIn("<Subject 2> raises a hand", result)
        self.assertNotIn("<Picture 4>", result)

    def test_background_description_does_not_reintroduce_original_people_video(self):
        result = prompt_for(
            [
                {
                    "position": "left",
                    "images": ["target"],
                    "description": "a woman in a red jacket",
                }
            ],
            2,
            "professional",
            scene_description="A green lawn and yellow tent.",
        )
        self.assertIn("a woman in a red jacket", result)
        self.assertIn("green lawn and yellow tent", result)
        self.assertNotIn("<Video 2>", result)

    def test_task_is_snapshot_and_mutations_do_not_change_saved_request(self):
        with patch.object(self.manager.executor, "submit"):
            task = self.manager.submit("generate", self.payload)
        self.payload["people"][0]["position"] = "right"
        task["request"]["people"][0]["images"].clear()
        stored = self.manager.get(task["id"])
        self.assertEqual(stored["request"]["people"][0]["position"], "left")
        self.assertEqual(stored["request"]["people"][0]["images"], [self.asset])

    def test_supplement_is_bound_to_the_current_subject_and_snapshotted(self):
        p = copy.deepcopy(self.payload)
        p["supplement"] = {
            "text": "只替换左侧人物，保留背景",
            "target": {"kind": "subject", "subject_index": 1, "track_id": 1},
        }
        with patch.object(self.manager.executor, "submit"):
            task = self.manager.submit("generate", p)
        stored = self.manager.get(task["id"])["request"]
        self.assertEqual(stored["supplement"]["target"]["subject_index"], 1)
        self.assertEqual(stored["supplement"]["text"], "只替换左侧人物，保留背景")
        p["supplement"]["text"] = "污染下一条"
        self.assertNotEqual(self.manager.get(task["id"])["request"]["supplement"]["text"], p["supplement"]["text"])

    def test_supplement_rejects_stale_subject_and_media_tags(self):
        with self.assertRaisesRegex(ValueError, "不匹配"):
            validate_supplement(
                {"text": "替换人物", "target": {"kind": "subject", "subject_index": 1, "track_id": 9}},
                self.payload["people"],
            )
        with self.assertRaisesRegex(ValueError, "素材标签"):
            validate_supplement({"text": "使用 <Picture 9>"}, self.payload["people"])

    def test_supplement_plan_rejects_tags_and_low_confidence(self):
        supplement = validate_supplement({"text": "保留背景"}, self.payload["people"])
        valid = validate_supplement_plan(
            {"directives": [{"operation": "preserve", "instruction_en": "Preserve the background.", "preserve": ["background"], "confidence": 0.9}]},
            supplement,
            self.payload["people"],
        )
        self.assertEqual(valid["schema"], "clone.supplement/v1")
        with self.assertRaisesRegex(ValueError, "不够明确"):
            validate_supplement_plan(
                {"directives": [{"operation": "preserve", "instruction_en": "Use <Picture 2>", "preserve": [], "confidence": 0.4}]},
                supplement,
                self.payload["people"],
            )

    def test_analysis_from_another_clip_is_rejected(self):
        p = copy.deepcopy(self.payload)
        p["analysis_id"] = self.analysis
        self.manager.tasks[self.analysis]["request"]["depth_id"] = "d" * 32
        with self.assertRaisesRegex(ValueError, "不匹配"):
            self.manager.validate_generation(p)

    def test_missing_images_and_duplicate_tracks_are_rejected(self):
        p = copy.deepcopy(self.payload)
        p["people"][0]["images"] = []
        with self.assertRaises(ValueError):
            self.manager.validate_generation(p)
        p = copy.deepcopy(self.payload)
        p["people"] *= 2
        p["analysis_id"] = self.analysis
        with self.assertRaisesRegex(ValueError, "不能重复"):
            self.manager.validate_generation(p)

    def test_total_reference_limit_is_enforced_before_queueing(self):
        p = copy.deepcopy(self.payload)
        p["people"][0]["images"] = [self.asset] * 10
        with self.assertRaisesRegex(ValueError, "9张"):
            self.manager.submit("generate", p)

    def test_invalid_seed_is_rejected_before_queueing(self):
        p = copy.deepcopy(self.payload)
        p["seed"] = "invalid"
        with patch.object(self.manager.executor, "submit") as submit:
            with self.assertRaises(ValueError):
                self.manager.submit("generate", p)
        submit.assert_not_called()

    def test_long_depth_clone_uses_same_aspect_safe_resolution_on_16gb_gpu(self):
        p = copy.deepcopy(self.payload)
        p["resolution"] = "0.3MP 3:4 - 480x640"
        self.manager.tasks[self.depth]["result"]["duration"] = 8.916666666666666
        with patch("app.clone_center._gpu_memory_total_gb", return_value=16.0):
            self.manager.validate_generation(p)
        self.assertEqual(p["requested_resolution"], "0.3MP 3:4 - 480x640")
        self.assertEqual(p["resolution"], "0.2MP 3:4 - 384x512")
        self.assertIn("保留原始时长", p["resolution_adjustment"])

    def test_long_depth_clone_keeps_selected_resolution_on_larger_gpu(self):
        p = copy.deepcopy(self.payload)
        p["resolution"] = "0.3MP 3:4 - 480x640"
        self.manager.tasks[self.depth]["result"]["duration"] = 8.916666666666666
        with patch("app.clone_center._gpu_memory_total_gb", return_value=24.0):
            self.manager.validate_generation(p)
        self.assertEqual(p["resolution"], "0.3MP 3:4 - 480x640")
        self.assertNotIn("resolution_adjustment", p)

    def test_cancel_is_terminal_and_cannot_be_overwritten_by_late_result(self):
        with patch.object(self.manager.executor, "submit"):
            t = self.manager.submit("generate", self.payload)
        self.manager.cancel(t["id"])
        self.manager.update(t["id"], status="done", result={"video": "bad"})
        self.assertEqual(self.manager.get(t["id"])["status"], "canceled")

    def test_restart_marks_interrupted_jobs_and_keeps_snapshot(self):
        with patch.object(self.manager.executor, "submit"):
            t = self.manager.submit("generate", self.payload)
        other = CloneManager(Mock(), lambda x: x, root=self.root)
        try:
            task = other.get(t["id"])
            self.assertEqual(task["status"], "error")
            self.assertEqual(task["request"]["people"], self.payload["people"])
        finally:
            other.executor.shutdown()

    def test_asset_ids_reject_path_traversal(self):
        for id in ["../secret", "a" * 31, "C:/secret"]:
            with self.assertRaises(ValueError):
                self.manager.folder(id)


if __name__ == "__main__":
    unittest.main()
