from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from unittest.mock import patch


CONFIG_PATH = Path(__file__).resolve().parents[1] / "app" / "config.py"


def load_config():
    spec = importlib.util.spec_from_file_location("cloud_test_config", CONFIG_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CloudConfigTests(unittest.TestCase):
    def test_cloud_paths_ports_models_and_sage_can_be_overridden(self) -> None:
        overrides = {
            "MINIMAX_COMFY_DIR": "/workspace/example/ComfyUI",
            "MINIMAX_COMFY_INPUT_DIR": "/workspace/example/input",
            "MINIMAX_COMFY_OUTPUT_DIR": "/workspace/example/output",
            "MINIMAX_COMFY_HOST": "10.0.0.8",
            "MINIMAX_COMFY_PORT": "18188",
            "MINIMAX_WEB_HOST": "0.0.0.0",
            "MINIMAX_WEB_PORT": "17860",
            "MINIMAX_TEXT_ENCODER_MODEL": "cloud-text-encoder.safetensors",
            "MINIMAX_SAGE_ATTENTION_ENABLED": "false",
        }
        with patch.dict(os.environ, overrides, clear=False):
            config = load_config()

        self.assertEqual(config.COMFY_DIR, Path("/workspace/example/ComfyUI").resolve())
        self.assertEqual(config.COMFY_INPUT_DIR, Path("/workspace/example/input").resolve())
        self.assertEqual(config.COMFY_OUTPUT_DIR, Path("/workspace/example/output").resolve())
        self.assertEqual(config.COMFY_HOST, "10.0.0.8")
        self.assertEqual(config.COMFY_PORT, 18188)
        self.assertEqual(config.WEB_HOST, "0.0.0.0")
        self.assertEqual(config.WEB_PORT, 17860)
        self.assertEqual(config.TEXT_ENCODER_MODEL, "cloud-text-encoder.safetensors")
        with patch.dict(os.environ, overrides, clear=False):
            self.assertFalse(config.sage_attention_enabled())

    def test_invalid_ports_keep_local_defaults(self) -> None:
        with patch.dict(
            os.environ,
            {"MINIMAX_COMFY_PORT": "invalid", "MINIMAX_WEB_PORT": "70000"},
            clear=False,
        ):
            config = load_config()

        self.assertEqual(config.COMFY_PORT, 8188)
        self.assertEqual(config.WEB_PORT, 7860)


if __name__ == "__main__":
    unittest.main()
