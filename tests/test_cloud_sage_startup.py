from __future__ import annotations

import unittest
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]


class CloudSageStartupTests(unittest.TestCase):
    def test_cloud_script_defaults_to_sage_without_one_shot_node_probe(self) -> None:
        script = (ROOT_DIR / "scripts" / "start_web_cloud.sh").read_text(encoding="utf-8")

        self.assertIn(
            'export MINIMAX_SAGE_ATTENTION_ENABLED="${MINIMAX_SAGE_ATTENTION_ENABLED:-true}"',
            script,
        )
        self.assertIn(
            'export MINIMAX_ACCELERATION_MODE="${MINIMAX_ACCELERATION_MODE:-sage_attention}"',
            script,
        )
        self.assertNotIn('urlopen("http://127.0.0.1:8188/object_info"', script)

    def test_supervisor_persists_sage_override_across_reboots(self) -> None:
        config = (ROOT_DIR / "deploy" / "minimax-h3-web.supervisor.conf").read_text(
            encoding="utf-8"
        )

        self.assertIn('MINIMAX_SAGE_ATTENTION_ENABLED="true"', config)
        self.assertIn('MINIMAX_ACCELERATION_MODE="sage_attention"', config)


if __name__ == "__main__":
    unittest.main()
