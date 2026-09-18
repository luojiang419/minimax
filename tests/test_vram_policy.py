from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.comfy_client import ComfyClient, ComfyError
from app.server import _generation_preflight


class VramPolicyTests(unittest.TestCase):
    def test_preflight_uses_configured_reserve_as_danger_threshold(self) -> None:
        resources = {
            "cpu": {"percent": 1.0},
            "memory": {"available_gb": 64.0},
            "disk": {},
            "gpu": [
                {
                    "memory_free_gb": 1.5,
                    "memory_total_gb": 16.0,
                    "percent": 10.0,
                }
            ],
            "policy": {
                "vram_reserve_gb": 2.0,
                "model_residency": "pinned_system_ram_dynamic_vram",
                "disk_offload": False,
            },
        }
        with patch("app.server._system_resources", return_value=resources), patch(
            "app.server._competition_processes", return_value=[]
        ):
            result = _generation_preflight()

        self.assertEqual(result["level"], "danger")
        self.assertEqual(result["policy"]["vram_reserve_gb"], 2.0)
        self.assertTrue(any("预留目标 2.0GB" in item["message"] for item in result["reasons"]))

    def test_generation_guard_rejects_when_office_reserve_is_already_consumed(self) -> None:
        client = ComfyClient()
        with (
            patch("app.comfy_client.comfy_vram_reserve_gb", return_value=2.0),
            patch("app.comfy_client.psutil.virtual_memory", return_value=SimpleNamespace(available=64 * 1024**3)),
            patch.object(client, "_nvidia_free_gb", return_value=1.5),
            patch.object(client, "free_memory"),
            patch("app.comfy_client.time.sleep"),
        ):
            with self.assertRaisesRegex(ComfyError, "低于办公预留"):
                client._ensure_generation_budget()

    def test_generation_guard_accepts_after_backend_releases_its_gpu_cache(self) -> None:
        client = ComfyClient()
        with (
            patch("app.comfy_client.comfy_vram_reserve_gb", return_value=2.0),
            patch("app.comfy_client.psutil.virtual_memory", return_value=SimpleNamespace(available=64 * 1024**3)),
            patch.object(client, "_nvidia_free_gb", side_effect=[1.5, 2.1]),
            patch.object(client, "free_memory") as free_memory,
            patch("app.comfy_client.time.sleep"),
        ):
            client._ensure_generation_budget()

        free_memory.assert_called_once_with()

    def test_generation_guard_allows_low_system_memory_when_vram_reserve_is_met(self) -> None:
        client = ComfyClient()
        with (
            patch("app.comfy_client.comfy_vram_reserve_gb", return_value=2.0),
            patch("app.comfy_client.psutil.virtual_memory", return_value=SimpleNamespace(available=3.8 * 1024**3)),
            patch.object(client, "_nvidia_free_gb", return_value=2.1),
        ):
            client._ensure_generation_budget()

    def test_preflight_does_not_report_low_system_memory(self) -> None:
        resources = {
            "cpu": {},
            "memory": {"available_gb": 3.8},
            "disk": {},
            "gpu": [
                {
                    "memory_free_gb": 8.0,
                    "memory_total_gb": 16.0,
                    "percent": 10.0,
                }
            ],
            "policy": {"vram_reserve_gb": 2.0},
        }
        with patch("app.server._system_resources", return_value=resources), patch(
            "app.server._competition_processes", return_value=[]
        ):
            result = _generation_preflight()

        self.assertEqual(result["level"], "ok")
        self.assertFalse(any(item["kind"] == "system_memory_low" for item in result["reasons"]))


if __name__ == "__main__":
    unittest.main()
