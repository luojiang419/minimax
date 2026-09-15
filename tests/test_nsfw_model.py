from __future__ import annotations

import copy
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app.acceleration import validate_acceleration_prompt
from app.comfy_client import ComfyClient, ComfyError
from app.config import (
    AFTERMIDNIGHT_PROFILE,
    HERETIC_TEXT_ENCODER_MODEL,
    HERETIC_TEXT_ENCODER_REVISION,
    HERETIC_TEXT_ENCODER_SHA256,
    NAUGHTYTIMES_LORA_MODEL,
    NAUGHTYTIMES_LORA_REVISION,
    NAUGHTYTIMES_LORA_SHA256,
    NAUGHTYTIMES_LORA_STRENGTH,
    NAUGHTYTIMES_PROFILE,
    NAUGHTYTIMES_STANDARD_PROFILE,
    NSFW_LORA_MODEL,
    NSFW_LORA_REVISION,
    NSFW_LORA_SHA256,
    SAGE_ATTENTION_NODE_CLASS,
    TURBO_LORA_MODEL,
    TURBO_LORA_NODE_CLASS,
    nsfw_enabled,
    nsfw_profile,
)
from app.h3_workflow import build_prompt, sanitize_request
from app.jobs import JobManager
from app.job_store import JobStore
from scripts import download_h3_models


REFERENCE_REQUEST = {
    "mode": "references",
    "prompt": "Two dancers moving through a midnight studio.",
    "reference_images": ["h3_refs/reference.png"],
    "steps": 12,
    "seed": 20260909,
}
KEYFRAME_REQUEST = {
    "prompt": "A city street after midnight.",
    "steps": 12,
    "seed": 20260909,
}
BASE_NODES = {
    name: {}
    for name in (
        "MiniMaxH3ImageToVideo",
        "MiniMaxH3ReferenceToVideo",
        "UNETLoader",
        "CLIPLoader",
        "VAELoader",
        "VAEDecodeAudio",
        "CreateVideo",
        "SaveVideo",
        "MiniMaxUnboundedBasicScheduler",
    )
}


class NsfwSettingsTests(unittest.TestCase):
    def test_download_is_pinned_to_domestic_mirror_revision_and_checksum(self) -> None:
        self.assertEqual(download_h3_models.NSFW_REVISION, NSFW_LORA_REVISION)
        self.assertEqual(download_h3_models.NSFW_SHA256, NSFW_LORA_SHA256)
        self.assertTrue(download_h3_models.NSFW_MIRRORS)
        self.assertTrue(all(
            url.startswith("https://hf-mirror.com/")
            and NSFW_LORA_REVISION in url
            for url in download_h3_models.NSFW_MIRRORS
        ))
        self.assertTrue(download_h3_models._is_non_retryable_http_error(RuntimeError("HTTP 404")))
        self.assertFalse(download_h3_models._is_non_retryable_http_error(RuntimeError("HTTP 429")))
        self.assertFalse(download_h3_models._is_non_retryable_http_error(ConnectionError("reset")))
        self.assertEqual(download_h3_models.NAUGHTYTIMES_REVISION, NAUGHTYTIMES_LORA_REVISION)
        self.assertEqual(download_h3_models.NAUGHTYTIMES_SHA256, NAUGHTYTIMES_LORA_SHA256)
        self.assertEqual(download_h3_models.HERETIC_REVISION, HERETIC_TEXT_ENCODER_REVISION)
        self.assertEqual(download_h3_models.HERETIC_SHA256, HERETIC_TEXT_ENCODER_SHA256)
        for mirrors in (download_h3_models.NAUGHTYTIMES_MIRRORS, download_h3_models.HERETIC_MIRRORS):
            self.assertTrue(mirrors)
            self.assertTrue(all(url.startswith("https://hf-mirror.com/") for url in mirrors))

    def test_missing_setting_defaults_off_and_boolean_values_are_respected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            self.assertFalse(nsfw_enabled(path))
            self.assertEqual(nsfw_profile(path), AFTERMIDNIGHT_PROFILE)
            path.write_text(json.dumps({"nsfw_enabled": True}), encoding="utf-8")
            self.assertTrue(nsfw_enabled(path))
            path.write_text(json.dumps({"nsfw_enabled": False}), encoding="utf-8")
            self.assertFalse(nsfw_enabled(path))

    def test_profile_setting_is_validated_and_environment_can_override(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            path.write_text(json.dumps({"nsfw_profile": NAUGHTYTIMES_PROFILE}), encoding="utf-8")
            self.assertEqual(nsfw_profile(path), NAUGHTYTIMES_PROFILE)
            path.write_text(json.dumps({"nsfw_profile": "unknown"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "nsfw_profile 无效"):
                nsfw_profile(path)
        with patch.dict(os.environ, {"MINIMAX_NSFW_PROFILE": AFTERMIDNIGHT_PROFILE}):
            self.assertEqual(nsfw_profile(), AFTERMIDNIGHT_PROFILE)

    def test_invalid_setting_and_environment_override_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            path.write_text(json.dumps({"nsfw_enabled": "yes"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "必须为布尔值"):
                nsfw_enabled(path)
        with patch.dict(os.environ, {"MINIMAX_NSFW_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "必须为 true 或 false"):
                nsfw_enabled()


class NsfwWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        # 工作流默认用 AfterMidnight，不能读取开发者当前选择的其它模型配置。
        defaults = patch.dict(os.environ, {"MINIMAX_NSFW_PROFILE": AFTERMIDNIGHT_PROFILE, "MINIMAX_NSFW_ENABLED": "false"})
        defaults.start()
        self.addCleanup(defaults.stop)

    def test_enabled_reference_mode_loads_v12_with_euler_beta(self) -> None:
        request = sanitize_request(REFERENCE_REQUEST)
        prompt = build_prompt(request, acceleration_mode="standard", nsfw_enabled=True)

        self.assertEqual(prompt["18"]["class_type"], TURBO_LORA_NODE_CLASS)
        self.assertEqual(prompt["18"]["inputs"]["lora_name"], NSFW_LORA_MODEL)
        self.assertEqual(prompt["18"]["inputs"]["strength_model"], 1.0)
        self.assertEqual(prompt["18"]["inputs"]["model"], ["6", 0])
        self.assertEqual(prompt["16"]["inputs"]["model"], ["18", 0])
        self.assertEqual(prompt["17"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(prompt["9"]["inputs"]["scheduler"], "beta")
        self.assertEqual(prompt["9"]["inputs"]["steps"], 12)
        validate_acceleration_prompt(prompt, "standard", nsfw_enabled=True)

    def test_naughtytimes_t2v_loads_pruned_v3_and_heretic_encoder(self) -> None:
        request = sanitize_request(KEYFRAME_REQUEST)
        prompt = build_prompt(
            request,
            acceleration_mode="standard",
            nsfw_enabled=True,
            nsfw_profile=NAUGHTYTIMES_PROFILE,
        )

        self.assertEqual(prompt["18"]["inputs"]["lora_name"], NAUGHTYTIMES_LORA_MODEL)
        self.assertEqual(prompt["18"]["inputs"]["strength_model"], NAUGHTYTIMES_LORA_STRENGTH)
        self.assertEqual(prompt["13"]["inputs"]["clip_name"], HERETIC_TEXT_ENCODER_MODEL)
        self.assertEqual(prompt["17"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(prompt["9"]["inputs"]["scheduler"], "simple")
        validate_acceleration_prompt(
            prompt,
            "standard",
            nsfw_enabled=True,
            nsfw_profile=NAUGHTYTIMES_PROFILE,
        )

    def test_naughtytimes_standard_profile_keeps_verified_int8_encoder(self) -> None:
        request = sanitize_request(KEYFRAME_REQUEST)
        prompt = build_prompt(
            request,
            acceleration_mode="standard",
            nsfw_enabled=True,
            nsfw_profile=NAUGHTYTIMES_STANDARD_PROFILE,
        )

        self.assertEqual(prompt["18"]["inputs"]["lora_name"], NAUGHTYTIMES_LORA_MODEL)
        self.assertNotEqual(prompt["13"]["inputs"]["clip_name"], HERETIC_TEXT_ENCODER_MODEL)
        validate_acceleration_prompt(
            prompt,
            "standard",
            nsfw_enabled=True,
            nsfw_profile=NAUGHTYTIMES_STANDARD_PROFILE,
        )

    def test_naughtytimes_does_not_load_for_reference_mode(self) -> None:
        request = sanitize_request(REFERENCE_REQUEST)
        prompt = build_prompt(
            request,
            acceleration_mode="standard",
            nsfw_enabled=True,
            nsfw_profile=NAUGHTYTIMES_PROFILE,
        )

        self.assertNotIn("18", prompt)
        self.assertNotEqual(prompt["13"]["inputs"]["clip_name"], HERETIC_TEXT_ENCODER_MODEL)
        self.assertEqual(prompt["17"]["inputs"]["sampler_name"], "res_multistep")

    def test_non_reference_mode_does_not_load_ref2va_lora(self) -> None:
        request = sanitize_request(KEYFRAME_REQUEST)
        prompt = build_prompt(request, acceleration_mode="standard", nsfw_enabled=True)

        self.assertFalse(any(
            node.get("inputs", {}).get("lora_name") == NSFW_LORA_MODEL
            for node in prompt.values()
        ))
        self.assertEqual(prompt["17"]["inputs"]["sampler_name"], "res_multistep")
        self.assertEqual(prompt["9"]["inputs"]["scheduler"], "simple")

    def test_turbo_nsfw_sage_chain_is_continuous(self) -> None:
        request = sanitize_request(REFERENCE_REQUEST)
        prompt = build_prompt(
            request,
            acceleration_mode="turbo_8step_sage",
            nsfw_enabled=True,
        )

        self.assertEqual(prompt["7"]["inputs"]["lora_name"], TURBO_LORA_MODEL)
        self.assertEqual(prompt["18"]["inputs"]["model"], ["7", 0])
        self.assertEqual(prompt["8"]["class_type"], SAGE_ATTENTION_NODE_CLASS)
        self.assertEqual(prompt["8"]["inputs"]["model"], ["18", 0])
        self.assertEqual(prompt["16"]["inputs"]["model"], ["8", 0])
        validate_acceleration_prompt(
            prompt,
            "turbo_8step_sage",
            nsfw_enabled=True,
        )

    def test_turbo_naughtytimes_sage_chain_keeps_beta_eight_steps(self) -> None:
        prompt = build_prompt(
            sanitize_request(KEYFRAME_REQUEST),
            acceleration_mode="turbo_8step_sage",
            nsfw_enabled=True,
            nsfw_profile=NAUGHTYTIMES_PROFILE,
        )

        self.assertEqual(prompt["7"]["inputs"]["lora_name"], TURBO_LORA_MODEL)
        self.assertEqual(prompt["18"]["inputs"]["lora_name"], NAUGHTYTIMES_LORA_MODEL)
        self.assertEqual(prompt["18"]["inputs"]["model"], ["7", 0])
        self.assertEqual(prompt["8"]["inputs"]["model"], ["18", 0])
        self.assertEqual(prompt["9"]["inputs"]["scheduler"], "beta")
        self.assertEqual(prompt["9"]["inputs"]["steps"], 8)
        validate_acceleration_prompt(
            prompt,
            "turbo_8step_sage",
            nsfw_enabled=True,
            nsfw_profile=NAUGHTYTIMES_PROFILE,
        )

    def test_missing_or_bypassed_nsfw_lora_is_blocked_before_backend_start(self) -> None:
        source = build_prompt(
            sanitize_request(REFERENCE_REQUEST),
            acceleration_mode="sage_attention",
            nsfw_enabled=True,
        )
        for damage in ("missing", "bypassed", "wrong_file", "wrong_sampler"):
            with self.subTest(damage=damage):
                prompt = copy.deepcopy(source)
                if damage == "missing":
                    del prompt["18"]
                elif damage == "bypassed":
                    prompt["7"]["inputs"]["model"] = ["6", 0]
                elif damage == "wrong_file":
                    prompt["18"]["inputs"]["lora_name"] = "other.safetensors"
                else:
                    prompt["17"]["inputs"]["sampler_name"] = "res_multistep"
                client = ComfyClient()
                with patch.object(client, "ensure_running") as start:
                    with self.assertRaisesRegex(ValueError, "NSFW 自动加载校验失败"):
                        client.run_prompt(
                            prompt,
                            expected_acceleration_mode="sage_attention",
                            expected_nsfw_enabled=True,
                        )
                    start.assert_not_called()

    def test_backend_model_list_must_contain_nsfw_lora(self) -> None:
        client = ComfyClient()
        for names, expected in (([], False), ([NSFW_LORA_MODEL], True)):
            info = {
                **BASE_NODES,
                TURBO_LORA_NODE_CLASS: {
                    "input": {"required": {"lora_name": [names]}}
                },
            }
            with patch.object(client, "_get_json", return_value=info):
                result = client.check_h3_nodes(
                    acceleration_mode="standard",
                    nsfw_enabled=True,
                )
            self.assertEqual(result["ok"], expected)
            self.assertEqual(result["nsfw_lora_ready"], expected)

    def test_naughtytimes_requires_lora_and_heretic_in_backend_lists(self) -> None:
        client = ComfyClient()
        ready_info = {
            **BASE_NODES,
            TURBO_LORA_NODE_CLASS: {
                "input": {"required": {"lora_name": [[NAUGHTYTIMES_LORA_MODEL]]}}
            },
            "CLIPLoader": {
                "input": {"required": {"clip_name": [[HERETIC_TEXT_ENCODER_MODEL]]}}
            },
        }
        for info, expected in ((ready_info, True), ({**ready_info, "CLIPLoader": {}}, False)):
            with patch.object(client, "_get_json", return_value=info):
                result = client.check_h3_nodes(
                    acceleration_mode="standard",
                    nsfw_enabled=True,
                    nsfw_profile=NAUGHTYTIMES_PROFILE,
                )
            self.assertEqual(result["ok"], expected)
            self.assertEqual(result["heretic_text_encoder_ready"], expected)

    def test_prompt_inference_distinguishes_naughtytimes_from_turbo_lora(self) -> None:
        prompt = build_prompt(
            sanitize_request(KEYFRAME_REQUEST),
            acceleration_mode="turbo_8step",
            nsfw_enabled=True,
            nsfw_profile=NAUGHTYTIMES_PROFILE,
        )
        client = ComfyClient()
        with (
            patch.object(client, "ensure_running"),
            patch.object(client, "_ensure_generation_budget"),
            patch.object(
                client,
                "check_h3_nodes",
                return_value={"ok": False, "missing": ["test stop"]},
            ) as check,
        ):
            with self.assertRaises(ComfyError):
                client.run_prompt(prompt)
        self.assertEqual(check.call_args.kwargs["acceleration_mode"], "turbo_8step")
        self.assertEqual(check.call_args.kwargs["nsfw_profile"], NAUGHTYTIMES_PROFILE)


class NsfwPersistenceTests(unittest.TestCase):
    def test_queued_t2v_job_persists_naughtytimes_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = JobStore(Path(temp_dir) / "jobs.sqlite3")
            manager = JobManager(store=store, migrate_legacy=False)
            try:
                with (
                    patch("app.jobs.acceleration_mode", return_value="standard"),
                    patch("app.jobs.nsfw_enabled", return_value=True),
                    patch("app.jobs.configured_nsfw_profile", return_value=NAUGHTYTIMES_PROFILE),
                    patch.object(manager._executor, "submit"),
                ):
                    job = manager.create(KEYFRAME_REQUEST)
                self.assertTrue(job.nsfw_enabled)
                self.assertEqual(job.nsfw_profile, NAUGHTYTIMES_PROFILE)
                self.assertEqual(store.get(job.id)["nsfw_profile"], NAUGHTYTIMES_PROFILE)
            finally:
                manager._executor.shutdown(wait=True)

    def test_queued_reference_job_keeps_submission_setting(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = JobStore(Path(temp_dir) / "jobs.sqlite3")
            manager = JobManager(store=store, migrate_legacy=False)
            try:
                with (
                    patch("app.jobs.acceleration_mode", return_value="standard"),
                    patch("app.jobs.nsfw_enabled", return_value=True),
                    patch("app.jobs.configured_nsfw_profile", return_value=AFTERMIDNIGHT_PROFILE),
                    patch.object(manager._executor, "submit") as submit,
                ):
                    job = manager.create(REFERENCE_REQUEST)
                self.assertTrue(job.nsfw_enabled)
                self.assertTrue(store.get(job.id)["nsfw_enabled"])
                self.assertEqual(store.get(job.id)["nsfw_profile"], AFTERMIDNIGHT_PROFILE)
                args = submit.call_args.args
                with (
                    patch("app.jobs.nsfw_enabled", return_value=False),
                    patch.object(
                        manager._comfy,
                        "run_prompt",
                        side_effect=RuntimeError("test stop"),
                    ) as run,
                ):
                    args[0](*args[1:])
                self.assertTrue(run.call_args.kwargs["expected_nsfw_enabled"])
                self.assertEqual(run.call_args.kwargs["expected_nsfw_profile"], AFTERMIDNIGHT_PROFILE)
            finally:
                manager._executor.shutdown(wait=True)

    def test_old_database_migration_preserves_unknown_nsfw_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "jobs.sqlite3"
            store = JobStore(path)
            store.save({"id": "old-job"})
            with closing(sqlite3.connect(path)) as connection:
                connection.execute("ALTER TABLE jobs DROP COLUMN nsfw_enabled")
                connection.execute("ALTER TABLE jobs DROP COLUMN nsfw_profile")
                connection.commit()
            restored = JobStore(path).get("old-job")
            self.assertIsNone(restored["nsfw_enabled"])
            self.assertIsNone(restored["nsfw_profile"])


if __name__ == "__main__":
    unittest.main()
