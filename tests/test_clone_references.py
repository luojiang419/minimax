import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from app.clone_center import prompt_for
from app.clone_references import prepare_reference


class ReferenceTests(unittest.TestCase):
    def test_motion_fields_cannot_copy_source_hair_or_clothes(self):
        from app.clone_worker import motion_description

        text = motion_description(
            {
                "people": [
                    {
                        "orientation": "back",
                        "screen_position": "center",
                        "pose": "wearing a white shirt",
                        "gaze": "forward",
                        "hair": "curly",
                    }
                ],
                "environment": "Palm trees and a signpost",
            }
        )
        self.assertIn("orientation: back", text)
        self.assertIn("Palm trees", text)
        self.assertNotIn("shirt", text)
        self.assertNotIn("curly", text)
        self.assertNotIn(
            "static",
            motion_description(
                {
                    "people": [{"orientation": "back", "framing": "full-body"}],
                    "camera": "static",
                }
            ),
        )

    def test_control_flag_survives_job_store_restart(self):
        from app.job_store import JobStore

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "jobs.sqlite3"
            JobStore(path).save({
                "id": "control", "depth_control": True,
                "control_video": "h3_refs/depth.mp4",
            })
            restored = JobStore(path).get("control")
            self.assertTrue(restored["depth_control"])
            self.assertEqual(restored["control_video"], "h3_refs/depth.mp4")
            JobStore(path).save({"id": "legacy"})
            self.assertFalse(JobStore(path).get("legacy")["depth_control"])
            self.assertIsNone(JobStore(path).get("legacy")["control_video"])

    def test_depth_control_reaches_sampler_and_is_opt_in(self):
        from app.h3_workflow import build_prompt, sanitize_request

        data = {
            "mode": "references",
            "prompt": "One person",
            "reference_images": ["one.png"],
            "reference_videos": ["source.mp4"],
            "seed": 123,
        }
        baseline = build_prompt(
            sanitize_request(data), acceleration_mode="standard", nsfw_enabled=False
        )
        self.assertNotIn("502", baseline)
        graph = build_prompt(
            sanitize_request({**data, "depth_control": True, "control_video": "depth.mp4"}),
            acceleration_mode="sage_attention",
            nsfw_enabled=False,
        )
        self.assertEqual(graph["16"]["inputs"]["model"], ["502", 0])
        self.assertEqual(graph["502"]["inputs"]["control_video"], ["362", 0])
        self.assertEqual(graph["362"]["inputs"]["image"], ["361", 0])
        self.assertEqual(graph["362"]["inputs"]["width"], 608)
        self.assertEqual(graph["362"]["inputs"]["height"], 352)
        self.assertEqual(graph["104"]["inputs"]["ref_videos.ref_video_0"], ["311", 0])
        self.assertEqual(graph["351"]["inputs"]["file"], "depth.mp4")
        self.assertEqual(graph["502"]["inputs"]["strength"], 1)
        self.assertEqual(graph["15"]["inputs"]["noise_seed"], 123)
        for invalid in (
            {**data, "depth_control": "true"},
            {**data, "depth_control": True},
        ):
            with self.assertRaises(ValueError):
                sanitize_request(invalid)

    def test_high_resolution_depth_uses_bounded_model_and_control(self):
        from app.h3_workflow import build_prompt, sanitize_request

        request = sanitize_request({
            "mode": "references", "prompt": "One person",
            "resolution": "0.6MP 16:9 - 1056x608", "duration": 6.04,
            "steps": 20, "seed": 123, "reference_images": ["one.png"],
            "control_video": "depth.mp4", "depth_control": True,
        })
        graph = build_prompt(request, acceleration_mode="standard", nsfw_enabled=False)
        self.assertEqual(graph["16"]["inputs"]["model"], ["502", 0])
        self.assertEqual(graph["502"]["inputs"]["model"], ["504", 0])
        self.assertEqual(graph["502"]["inputs"]["low_vram_chunk_rows"], 2048)
        self.assertEqual(graph["504"]["inputs"]["model"], ["503", 0])
        self.assertEqual(graph["503"]["inputs"]["qkv_streaming_mode"], "Forced")
        self.assertEqual(graph["9"]["inputs"]["steps"], 20)
        higher = sanitize_request({
            "mode": "references", "prompt": "One person",
            "resolution": "0.8MP 16:9 - 1216x672", "duration": 6.04,
            "steps": 20, "seed": 123, "reference_images": ["one.png"],
            "control_video": "depth.mp4", "depth_control": True,
        })
        higher_graph = build_prompt(higher, acceleration_mode="standard", nsfw_enabled=False)
        self.assertEqual(higher_graph["503"]["inputs"]["chunk_rows"], 1024)
        self.assertEqual(higher_graph["502"]["inputs"]["low_vram_chunk_rows"], 1024)
        with self.assertRaisesRegex(ValueError, "标准注意力"):
            build_prompt(request, acceleration_mode="sage_attention", nsfw_enabled=False)

        from app.acceleration import validate_acceleration_prompt
        from app.config import AFTERMIDNIGHT_PROFILE

        nsfw_graph = build_prompt(
            request, acceleration_mode="standard", nsfw_enabled=True,
            nsfw_profile=AFTERMIDNIGHT_PROFILE,
        )
        validate_acceleration_prompt(
            nsfw_graph, "standard", nsfw_enabled=True,
            nsfw_profile=AFTERMIDNIGHT_PROFILE,
        )

    def test_motion_timeline_preserves_detected_cut_timestamp(self):
        prompt = prompt_for(
            [{"images": ["a"], "position": "center"}],
            5,
            "portrait",
            motion_observations=[
                {"time": 0, "description": "Rear view walking away.", "cut": False},
                {"time": 2.875, "description": "Seated close view.", "cut": True},
            ],
        )
        self.assertIn("[Shot 2] At 00:02.875", prompt)
        self.assertIn("Rear view walking away.", prompt)

    def test_only_explicit_triptych_gutters_split(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            image = Image.new("RGB", (900, 500), "gray")
            draw = ImageDraw.Draw(image)
            for x in (300, 600):
                draw.rectangle((x - 2, 0, x + 2, 499), fill="white")
            image.save(source)
            result = prepare_reference(source, root / "prepared", "sheet")
            self.assertEqual(len(result), 3)
            for path in result:
                with Image.open(path) as panel:
                    self.assertAlmostEqual(panel.width, 300, delta=2)
            Image.new("RGB", (900, 500), "gray").save(source)
            self.assertEqual(len(prepare_reference(source, root, "plain")), 1)
            Image.new("RGB", (900, 500), "white").save(source)
            self.assertEqual(len(prepare_reference(source, root, "blank")), 1)

    def test_three_views_define_one_person_and_keep_source_cuts(self):
        prompt = prompt_for(
            [
                {
                    "images": ["sheet"],
                    "prepared_images": ["a", "b", "c"],
                    "position": "center",
                }
            ],
            5,
            "portrait",
        )
        self.assertIn("<Picture 1>, <Picture 2>, <Picture 3>", prompt)
        self.assertIn("Show exactly 1 person(s)", prompt)
        self.assertIn("Preserve the depth-control cut timing", prompt)
        self.assertNotIn("one continuous camera view", prompt)
