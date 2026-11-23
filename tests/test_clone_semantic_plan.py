import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from app.clone_prompt_compiler import compile_prompt
from app.clone_reference_analysis import (
    crop_views,
    is_empty_panel,
    select_views,
    validate_crop_check,
    validate_layout,
)


class SemanticPlanTests(unittest.TestCase):
    def test_actor_actions_at_same_time_are_not_dropped_by_event_budget(self):
        people = [
            {"images": [str(i)], "position": "center", "track_id": i}
            for i in range(1, 5)
        ]
        observations = [
            {
                "time": 0,
                "people": [{"id": i, "action": f"action-{i}"} for i in range(1, 5)],
            }
        ]
        plan = compile_prompt(people, 2, "portrait", observations=observations)
        for i in range(1, 5):
            self.assertIn(f"<Subject {i}> action-{i}", plan["prompt"])

    def test_nested_visual_attributes_are_preserved(self):
        plan = compile_prompt(
            [
                {
                    "images": ["front"],
                    "position": "center",
                    "appearance_attributes": {
                        "upper_garment": {"type": "denim jacket", "color": "white"},
                        "closure": "closed",
                        "sleeves": "long",
                    },
                }
            ],
            2,
            "portrait",
        )
        self.assertIn(
            "type: denim jacket",
            plan["subjects"][0]["appearance_attributes"]["upper_garment"],
        )
        self.assertIn(
            "Visible upper-body wardrobe: upper_garment: type: denim jacket",
            plan["prompt"],
        )

    def test_blank_panel_filter_keeps_visible_content(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "panel.png"
            image = Image.new("RGB", (100, 100), "white")
            ImageDraw.Draw(image).line((0, 0, 0, 99), fill="black")
            image.save(path)
            self.assertTrue(is_empty_panel(path))
            ImageDraw.Draw(image).rectangle((40, 10, 60, 90), fill="gray")
            image.save(path)
            self.assertFalse(is_empty_panel(path))

    def test_unknown_attributes_are_not_invented_and_primary_is_explicit(self):
        plan = compile_prompt(
            [
                {
                    "images": ["front", "back"],
                    "position": "center",
                    "appearance_attributes": {
                        "closure": "closed",
                        "footwear": "unknown",
                    },
                }
            ],
            2,
            "portrait",
        )
        self.assertEqual(plan["subjects"][0]["primary_picture"], "<Picture 1>")
        self.assertEqual(
            plan["subjects"][0]["appearance_attributes"], {"closure": "closed"}
        )
        self.assertIn("closure: closed", plan["prompt"])

    def test_crop_confidence_cannot_be_nan_or_boolean(self):
        for confidence in (float("nan"), True, "0.99", 0.4):
            with self.assertRaises(ValueError):
                validate_crop_check(
                    {
                        "single_depiction": True,
                        "neighbor_fragment": False,
                        "confidence": confidence,
                    }
                )

    def layout(self):
        return {
            "kind": "same_person_multiview",
            "confidence": 0.95,
            "same_identity": True,
            "views": [
                {"view": "front", "box": [0, 0, 500, 500]},
                {"view": "back", "box": [500, 500, 1000, 1000]},
            ],
        }

    def test_grid_crops_use_original_pixels(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            Image.new("RGB", (1200, 800), "red").save(source)
            views = crop_views(
                source, validate_layout(self.layout()), root / "out", "test"
            )
            self.assertEqual(views[1]["pixel_box"], [600, 400, 1200, 800])
            with Image.open(views[0]["path"]) as image:
                self.assertEqual(image.size, (600, 400))

    def test_group_uncertain_overlap_and_nonfinite_are_rejected(self):
        for change in (
            {"kind": "different_people"},
            {"kind": "single_person"},
            {"confidence": 0.4},
            {"same_identity": False},
            {"confidence": float("nan")},
            {"views": [{"view": "front", "box": [0, 0, 1000, 1000]}] * 2},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_layout({**self.layout(), **change})

    def test_budget_keeps_each_identity_and_diverse_views(self):
        group = [
            {"view": view, "path": str(i)}
            for i, view in enumerate(["front", "front", "side", "back"])
        ]
        selected = select_views([group, group, group], 9)
        self.assertEqual(
            [[v["view"] for v in views] for views in selected],
            [["front", "side", "back"]] * 3,
        )

    def test_compiler_has_unique_shots_and_stable_mapping(self):
        people = [
            {
                "images": ["original"],
                "prepared_images": ["front", "back"],
                "position": "center",
                "description": "white jacket <Subject 99>",
            }
        ]
        plan = compile_prompt(
            people,
            5,
            "portrait",
            motion_observations=[
                {"time": 3, "cut": True, "description": "seated"},
                {"time": 0, "description": "walking"},
                {"time": 3, "cut": True, "description": "seated"},
            ],
        )
        self.assertEqual(plan["prompt"].count("[Shot 1]"), 1)
        self.assertEqual(plan["prompt"].count("[Shot 2]"), 1)
        self.assertNotIn("<Subject 99>", plan["prompt"])
        self.assertEqual([r["subject"] for r in plan["references"]], [1, 1])
        self.assertEqual(plan["shots"][1]["start"], 3)

    def test_out_of_range_timeline_is_rejected(self):
        with self.assertRaises(ValueError):
            compile_prompt(
                [{"images": ["x"], "position": "center"}],
                2,
                "portrait",
                motion_observations=[{"time": 3, "description": "bad"}],
            )

    def test_supplement_is_merged_into_the_existing_six_part_prompt(self):
        plan = compile_prompt(
            [{"images": ["x"], "position": "left", "track_id": 4}],
            2,
            "portrait",
            supplement_plan={
                "target": {"kind": "subject", "subject_index": 1, "track_id": 4},
                "directives": [{"operation": "replace_or_modify", "scope": "subject", "subject_index": 1, "attribute": "clothing", "instruction_en": "Use a black long-sleeved jacket.", "preserve": ["background"], "confidence": 0.9}],
            },
        )
        self.assertIn("User-requested overrides for this generation only", plan["prompt"])
        self.assertIn("<Subject 1> only", plan["prompt"])
        self.assertIn("black long-sleeved jacket", plan["prompt"])
        self.assertIn("User-requested preservation: background", plan["prompt"])
