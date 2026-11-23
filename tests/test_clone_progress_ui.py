"""Guard the clone task polling path against stale client-side task gates."""

from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CloneProgressUiTests(unittest.TestCase):
    def test_pending_task_status_is_always_rendered_from_server_snapshot(self) -> None:
        javascript = (ROOT / "web/clone-center/app.js").read_text(encoding="utf-8")
        self.assertIn("let task = pending && state.jobs.find((t) => t.id === pending.id);", javascript)
        self.assertIn("if (task) {", javascript)
        self.assertNotIn("pending.epoch === state.epoch", javascript)
        self.assertIn('"done", "error", "canceled"', javascript)
        self.assertIn('cache: "no-store"', javascript)
        self.assertIn("/tasks/${pending.id}?refresh=${Date.now()}", javascript)


if __name__ == "__main__":
    unittest.main()
