import copy
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app.acceleration import validate_acceleration_prompt
from app.comfy_client import ComfyClient
from app.config import SAGE_ATTENTION_NODE_CLASS, TURBO_LORA_NODE_CLASS, TURBO_LORA_MODEL
from app.h3_workflow import build_prompt, sanitize_request
from app.jobs import JobManager
from app.job_store import JobStore

REQUEST = {"prompt": "A red sailboat on a quiet lake.", "steps": 12, "seed": 90781}
BASE_NODES = {name: {} for name in (
    "MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo", "UNETLoader", "CLIPLoader",
    "VAELoader", "VAEDecodeAudio", "CreateVideo", "SaveVideo", "MiniMaxUnboundedBasicScheduler",
)}


class TurboAutoLoadingTests(unittest.TestCase):
    def test_missing_acceleration_nodes_are_rejected(self):
        client = ComfyClient()
        with patch.object(client, "_get_json", return_value=BASE_NODES):
            result = client.check_h3_nodes(acceleration_mode="turbo_8step_sage")
        self.assertFalse(result["ok"])
        self.assertIn(TURBO_LORA_NODE_CLASS, result["missing"])
        self.assertIn(SAGE_ATTENTION_NODE_CLASS, result["missing"])

    def test_lora_must_exist_in_backend_model_list(self):
        client = ComfyClient()
        for names, expected in (([], False), ([TURBO_LORA_MODEL], True)):
            info = {**BASE_NODES, TURBO_LORA_NODE_CLASS: {"input": {"required": {"lora_name": [names]}}}}
            with patch.object(client, "_get_json", return_value=info):
                self.assertEqual(client.check_h3_nodes(acceleration_mode="turbo_8step")["ok"], expected)

    def test_both_turbo_modes_automatically_connect_lora(self):
        for mode in ("turbo_8step", "turbo_8step_sage"):
            with self.subTest(mode=mode):
                prompt = build_prompt(sanitize_request(REQUEST), acceleration_mode=mode)
                validate_acceleration_prompt(prompt, mode)
                self.assertEqual(prompt["7"]["inputs"]["lora_name"], TURBO_LORA_MODEL)

    def test_missing_bypassed_wrong_or_disabled_lora_is_blocked_before_backend_start(self):
        for mode in ("turbo_8step", "turbo_8step_sage"):
            source = build_prompt(sanitize_request(REQUEST), acceleration_mode=mode)
            for damage in ("missing", "bypassed", "disabled", "wrong_file", "wrong_steps"):
                with self.subTest(mode=mode, damage=damage):
                    prompt = copy.deepcopy(source)
                    if damage == "missing":
                        del prompt["7"]
                    elif damage == "bypassed":
                        target = "8" if mode.endswith("sage") else "16"
                        prompt[target]["inputs"]["model"] = ["6", 0]
                    elif damage == "disabled":
                        prompt["7"]["inputs"]["strength_model"] = 0
                    elif damage == "wrong_file":
                        prompt["7"]["inputs"]["lora_name"] = "other.safetensors"
                    else:
                        prompt["9"]["inputs"]["steps"] = 12
                    client = ComfyClient()
                    with patch.object(client, "ensure_running") as start:
                        with self.assertRaisesRegex(ValueError, "Turbo 自动加载校验失败"):
                            client.run_prompt(prompt, expected_acceleration_mode=mode)
                        start.assert_not_called()

    def test_ordinary_eight_steps_do_not_imply_turbo(self):
        for mode in ("standard", "sage_attention"):
            prompt = build_prompt(sanitize_request({**REQUEST, "steps": 8}), acceleration_mode=mode)
            validate_acceleration_prompt(prompt, mode)
            self.assertNotIn(TURBO_LORA_NODE_CLASS, [node['class_type'] for node in prompt.values()])

    def test_queued_mode_is_persisted_and_not_re_read_at_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp) / "jobs.sqlite3")
            manager = JobManager(store=store, migrate_legacy=False)
            try:
                with patch("app.jobs.acceleration_mode", return_value="turbo_8step"), patch.object(manager._executor, "submit") as submit:
                    job = manager.create(REQUEST)
                self.assertEqual(store.get(job.id)["acceleration_mode"], "turbo_8step")
                self.assertEqual(job.steps, 8)
                args = submit.call_args.args
                with patch("app.jobs.acceleration_mode", return_value="sage_attention"), patch.object(manager._comfy, "run_prompt", side_effect=RuntimeError("test stop")) as run:
                    args[0](*args[1:])
                self.assertEqual(run.call_args.kwargs["expected_acceleration_mode"], "turbo_8step")
                validate_acceleration_prompt(run.call_args.args[0], "turbo_8step")
            finally:
                manager._executor.shutdown(wait=True)

    def test_old_database_migration_preserves_unknown_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs.sqlite3"
            store = JobStore(path)
            store.save({"id": "old-eight-step", "steps": 8})
            with closing(sqlite3.connect(path)) as connection:
                connection.execute("ALTER TABLE jobs DROP COLUMN acceleration_mode")
                connection.commit()
            restored = JobStore(path).get("old-eight-step")
            self.assertEqual(restored["steps"], 8)
            self.assertIsNone(restored["acceleration_mode"])


if __name__ == "__main__":
    unittest.main()
