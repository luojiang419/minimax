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
    def test_missing_or_invalid_settings_do_not_reserve_vram(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            self.assertEqual(comfy_vram_headroom_gb(path), 0.0)
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(comfy_vram_headroom_gb(path), 0.0)
            path.write_text(json.dumps({"vram_headroom_gb": 20}), encoding="utf-8")
            self.assertEqual(comfy_vram_headroom_gb(path), 0.0)

    def test_legacy_settings_and_environment_cannot_restore_office_reservation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            path.write_text(json.dumps({"vram_headroom_gb": 2, "vram_reserve_gb": 4}), encoding="utf-8")
            self.assertEqual(comfy_vram_headroom_gb(path), 0.0)
            with patch.dict(os.environ, {"COMFY_VRAM_HEADROOM_GB": "0.5"}):
                self.assertEqual(comfy_vram_headroom_gb(path), 0.0)

            with patch.dict(
                os.environ,
                {"COMFY_VRAM_RESERVE_GB": "3", "COMFY_VRAM_HEADROOM_GB": "0.5"},
            ):
                self.assertEqual(comfy_vram_reserve_gb(path), 0.0)

    def test_command_explicitly_disables_backend_default_reservation(self) -> None:
        with patch("app.comfy_client.comfy_vram_reserve_gb", return_value=2.0):
            command = _build_comfy_command()
        self.assertEqual(
            command[-4:], ["--reserve-vram", "2", "--vram-headroom", "2"]
        )

        with patch("app.comfy_client.comfy_vram_reserve_gb", return_value=0.0):
            command = _build_comfy_command()
        self.assertEqual(command[command.index("--reserve-vram") + 1], "0")
        if os.name == 'nt':
            self.assertEqual(command[command.index("--vram-headroom") + 1], "0")

    def test_browser_returns_zero_and_legacy_save_preserves_other_settings(self) -> None:
        from app import browser_settings, browser_workbench, config

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'settings.json'
            path.write_text(json.dumps({'vram_reserve_gb': 4, 'default_steps': 24}), encoding='utf-8')
            with patch.object(config, 'CONTROL_PANEL_SETTINGS_FILE', path), patch('app.h3_auto_acceleration.ensure_policy'):
                self.assertEqual(browser_workbench.panel_settings()['vram_reserve_gb'], 0.0)
                browser_settings.execute('set_vram_reserve', {'reserveGb': 2}, Path(temp_dir))
            self.assertEqual(json.loads(path.read_text()), {'vram_reserve_gb': 0.0, 'default_steps': 24})


if __name__ == "__main__":
    unittest.main()
