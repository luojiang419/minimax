from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.comfy_client import _build_comfy_command
from app.config import comfy_vram_headroom_gb, comfy_vram_reserve_gb


class VramHeadroomSettingsTests(unittest.TestCase):
    def test_missing_or_invalid_settings_default_to_two_gb(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            self.assertEqual(comfy_vram_headroom_gb(path), 2.0)
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(comfy_vram_headroom_gb(path), 2.0)
            path.write_text(json.dumps({"vram_headroom_gb": 20}), encoding="utf-8")
            self.assertEqual(comfy_vram_headroom_gb(path), 2.0)

    def test_saved_setting_and_environment_override_are_respected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            path.write_text(json.dumps({"vram_headroom_gb": 0}), encoding="utf-8")
            self.assertEqual(comfy_vram_headroom_gb(path), 0.0)
            with patch.dict(os.environ, {"COMFY_VRAM_HEADROOM_GB": "0.5"}):
                self.assertEqual(comfy_vram_headroom_gb(path), 0.5)

            with patch.dict(
                os.environ,
                {"COMFY_VRAM_RESERVE_GB": "3", "COMFY_VRAM_HEADROOM_GB": "0.5"},
            ):
                self.assertEqual(comfy_vram_reserve_gb(path), 3.0)

    def test_command_adds_or_removes_vram_reserve(self) -> None:
        with patch("app.comfy_client.comfy_vram_reserve_gb", return_value=2.0):
            command = _build_comfy_command()
        self.assertEqual(
            command[-4:], ["--reserve-vram", "2", "--vram-headroom", "2"]
        )

        with patch("app.comfy_client.comfy_vram_reserve_gb", return_value=0.0):
            command = _build_comfy_command()
        self.assertNotIn("--reserve-vram", command)
        self.assertNotIn("--vram-headroom", command)


if __name__ == "__main__":
    unittest.main()
