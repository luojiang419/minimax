import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import (
    SAGE_ATTENTION_NODE_CLASS,
    TURBO_LORA_MODEL,
    TURBO_LORA_NODE_CLASS,
    acceleration_mode,
    sage_attention_enabled,
)
from app.h3_workflow import H3Request, build_prompt


def sample_request() -> H3Request:
    return H3Request(
        mode="keyframes",
        prompt="A quiet test shot with clear ambient sound.",
        resolution="0.2MP 16:9 - 608x352",
        duration=2.0,
        steps=8,
        seed=1234,
    )


class SageAttentionSettingsTests(unittest.TestCase):
    def test_missing_settings_default_but_invalid_settings_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            self.assertTrue(sage_attention_enabled(path))
            path.write_text("not json", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "已阻止按默认模式生成"):
                sage_attention_enabled(path)

    def test_partial_write_is_retried_without_switching_turbo_to_sage(self) -> None:
        with patch.object(Path, "read_text", side_effect=['', '{', '{"acceleration_mode":"turbo_8step"}']), patch("app.config.time.sleep"):
            self.assertEqual(acceleration_mode(Path("settings.json")), "turbo_8step")

    def test_invalid_explicit_mode_does_not_fall_back_to_legacy_sage(self) -> None:
        with patch.object(Path, "read_text", return_value='{"acceleration_mode":"turbo_typo","sage_attention_enabled":true}'):
            with self.assertRaisesRegex(ValueError, "acceleration_mode 无效"):
                acceleration_mode(Path("settings.json"))

    def test_boolean_setting_is_respected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            path.write_text(json.dumps({"sage_attention_enabled": False}), encoding="utf-8")
            self.assertFalse(sage_attention_enabled(path))
            path.write_text(json.dumps({"sage_attention_enabled": True}), encoding="utf-8")
            self.assertTrue(sage_attention_enabled(path))


class SageAttentionWorkflowTests(unittest.TestCase):
    def test_cloud_environment_forces_default_api_prompt_to_use_sage(self) -> None:
        with patch.dict(os.environ, {"MINIMAX_SAGE_ATTENTION_ENABLED": "true"}):
            prompt = build_prompt(sample_request())

        self.assertEqual(prompt["7"]["class_type"], SAGE_ATTENTION_NODE_CLASS)
        self.assertEqual(prompt["16"]["inputs"]["model"], ["7", 0])

    def test_enabled_inserts_patch_only_on_guider_path(self) -> None:
        prompt = build_prompt(sample_request(), use_sage_attention=True)

        self.assertEqual(prompt["7"]["class_type"], SAGE_ATTENTION_NODE_CLASS)
        self.assertEqual(prompt["7"]["inputs"]["model"], ["6", 0])
        self.assertEqual(prompt["7"]["inputs"]["sage_attention"], "auto")
        self.assertEqual(prompt["16"]["inputs"]["model"], ["7", 0])
        self.assertEqual(prompt["9"]["inputs"]["model"], ["6", 0])

    def test_turbo_mode_injects_lora_and_uses_eight_step_schedule(self) -> None:
        prompt = build_prompt(sample_request(), acceleration_mode="turbo_8step")

        self.assertEqual(prompt["7"]["class_type"], TURBO_LORA_NODE_CLASS)
        self.assertEqual(prompt["7"]["inputs"]["lora_name"], TURBO_LORA_MODEL)
        self.assertEqual(prompt["16"]["inputs"]["model"], ["7", 0])
        self.assertEqual(prompt["9"]["inputs"]["scheduler"], "beta")
        self.assertEqual(prompt["9"]["inputs"]["steps"], 8)
        self.assertEqual(prompt["17"]["inputs"]["sampler_name"], "euler")

    def test_turbo_sage_mode_chains_lora_into_sage_attention(self) -> None:
        prompt = build_prompt(sample_request(), acceleration_mode="turbo_8step_sage")

        self.assertEqual(prompt["7"]["class_type"], TURBO_LORA_NODE_CLASS)
        self.assertEqual(prompt["8"]["class_type"], SAGE_ATTENTION_NODE_CLASS)
        self.assertEqual(prompt["8"]["inputs"]["model"], ["7", 0])
        self.assertEqual(prompt["16"]["inputs"]["model"], ["8", 0])
        self.assertEqual(prompt["9"]["inputs"]["steps"], 8)

    def test_acceleration_mode_setting_migrates_legacy_boolean(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            path.write_text(json.dumps({"sage_attention_enabled": False}), encoding="utf-8")
            self.assertEqual(acceleration_mode(path), "standard")
            path.write_text(json.dumps({"acceleration_mode": "turbo_8step"}), encoding="utf-8")
            self.assertEqual(acceleration_mode(path), "turbo_8step")

    def test_disabled_keeps_original_model_connections(self) -> None:
        prompt = build_prompt(sample_request(), use_sage_attention=False)

        self.assertNotIn("7", prompt)
        self.assertEqual(prompt["16"]["inputs"]["model"], ["6", 0])
        self.assertEqual(prompt["9"]["inputs"]["model"], ["6", 0])


if __name__ == "__main__":
    unittest.main()
