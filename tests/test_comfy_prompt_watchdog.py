from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from app.comfy_client import ComfyClient, ComfyError


class ComfyPromptWatchdogTests(unittest.TestCase):
    def test_submission_callback_runs_after_comfy_returns_prompt_id(self) -> None:
        client = ComfyClient()
        client.ensure_running = lambda: None
        client._ensure_generation_budget = lambda: None
        client.check_h3_nodes = lambda **_: {"ok": True, "missing": []}
        client._post_json = lambda *_args, **_kwargs: {"prompt_id": "accepted-prompt"}
        client._get_json = lambda *_args, **_kwargs: {
            "accepted-prompt": {"status": {"status_str": "success"}}
        }
        client._copy_latest_video = lambda *_args, **_kwargs: Path("result.mp4")
        callbacks = []

        client.run_prompt({}, on_submitted=lambda prompt_id: callbacks.append(prompt_id))

        self.assertEqual(callbacks, ["accepted-prompt"])

    def test_cancel_prompt_targets_only_the_requested_comfy_job(self) -> None:
        client = ComfyClient()
        calls = []
        client._post_json = lambda path, payload: calls.append((path, payload)) or {"cancelled": True}

        cancelled = client.cancel_prompt("accepted-prompt")

        self.assertTrue(cancelled)
        self.assertEqual(calls, [("/api/jobs/accepted-prompt/cancel", b"{}")])

    def test_missing_prompt_is_failed_instead_of_waiting_for_two_hours(self) -> None:
        client = ComfyClient()
        client.ensure_running = lambda: None
        client._ensure_generation_budget = lambda: None
        client.check_h3_nodes = lambda **_: {"ok": True, "missing": []}
        client._post_json = lambda *_args, **_kwargs: {"prompt_id": "lost-prompt"}
        client._get_json = lambda *_args, **_kwargs: {}
        client._copy_latest_video = lambda *_args, **_kwargs: None

        calls = [0]

        def fake_time() -> int:
            value = 0 if calls[0] < 3 else 31
            calls[0] += 1
            return value

        with patch("app.comfy_client.time.time", side_effect=fake_time), patch(
            "app.comfy_client.time.sleep", return_value=None
        ):
            with self.assertRaises(ComfyError) as ctx:
                client.run_prompt({}, timeout_seconds=600)

        self.assertIn("未执行已提交的任务", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
