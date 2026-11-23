import copy
import unittest

from app.clone_center import validate_supplement
from app.clone_prompt_compiler import compile_prompt
from app.clone_supplement import SECTIONS, merge_prompt, split_prompt, validate_plan


class SupplementTests(unittest.TestCase):
    def setUp(self):
        self.people = [
            {"images": ["left.png"], "position": "left", "track_id": 7,
             "description": "A person in a red short-sleeved shirt", "appearance_attributes": {"upper_garment": "red shirt", "sleeves": "short", "hair": "black"}},
            {"images": ["right.png"], "position": "right", "track_id": 9},
        ]
        self.request = validate_supplement({"text": "改成黑色长袖夹克\n保留脸", "target": {"kind": "subject", "subject_index": 1, "track_id": 7}}, self.people)
        self.raw = {"status": "ready", "directives": [{"operation": "replace_or_modify", "scope": "subject", "subject_index": 1, "attribute": "clothing", "instruction_en": "Wear a black long-sleeved jacket.", "preserve": ["face"], "confidence": .95}]}

    def test_clothing_override_removes_conflicting_locks_only_for_target(self):
        plan = validate_plan(self.raw, self.request, self.people)
        result = compile_prompt(self.people, 2, "portrait", supplement_plan=plan)
        prompt = result["prompt"]
        self.assertEqual(tuple(split_prompt(prompt)), SECTIONS)
        self.assertNotIn("red shirt", prompt)
        self.assertNotIn("red short-sleeved", prompt)
        self.assertIn("black long-sleeved jacket", prompt)
        self.assertIn("<Subject 1> only (clothing)", prompt)
        self.assertIn("<Subject 2>: fully_preserved", prompt)
        self.assertIn("<Subject 2> must keep its assigned identity and full reference appearance", prompt)
        self.assertIn("Environment protection: retain the depth-defined spatial layout", prompt)
        self.assertEqual(plan["protected_subjects"], [2])
        self.assertEqual(self.people[0]["appearance_attributes"]["sleeves"], "short")
        self.assertEqual(result["subjects"][0]["appearance_attributes"], {"hair": "black"})

    def test_rejects_ambiguity_conflict_and_source_pixel_preservation(self):
        for status in ["needs_clarification", "conflict", "unsupported", None]:
            with self.subTest(status=status), self.assertRaises(ValueError):
                validate_plan({**self.raw, "status": status}, self.request, self.people)

    def test_rejects_cross_target_invalid_scope_and_non_english(self):
        for patch in [
            {"subject_index": 2}, {"subject_index": True}, {"attribute": "identity"},
            {"confidence": 1.1}, {"confidence": float("nan")}, {"operation": "remove"},
            {"instruction_en": "改为夹克"}, {"instruction_en": "Change Subject 2"},
            {"preserve": ["background"] * 11}, {"preserve": ["x" * 161]},
        ]:
            raw = copy.deepcopy(self.raw)
            raw["directives"][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_plan(raw, self.request, self.people)
        with self.assertRaises(ValueError):
            validate_plan({**self.raw, "directives": self.raw["directives"] * 7}, self.request, self.people)

    def test_manual_merge_keeps_exactly_six_sections_and_no_mutation(self):
        prompt = compile_prompt(self.people, 2, "portrait")["prompt"]
        plan = validate_plan(self.raw, self.request, self.people)
        merged = merge_prompt(prompt, plan)
        self.assertEqual(tuple(split_prompt(merged)), SECTIONS)
        self.assertEqual(split_prompt(merged)["non_diegetic_music"], "N/A")
        self.assertNotIn("overrides", prompt)
        with self.assertRaises(ValueError):
            merge_prompt("plain unstructured text", plan)

    def test_all_target_does_not_claim_other_people_are_protected(self):
        request = validate_supplement({"text": "给人物换衣服", "target": {"kind": "all"}}, self.people)
        plan = validate_plan(self.raw, request, self.people)
        self.assertEqual(plan["protected_subjects"], [])

    def test_empty_and_multiline_input(self):
        self.assertNotIn("\n", self.request["text"])
        self.assertIsNone(validate_supplement({"text": "  \n "}, self.people))


if __name__ == "__main__":
    unittest.main()
