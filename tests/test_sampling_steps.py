from __future__ import annotations

import importlib.util
from html.parser import HTMLParser
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from app.comfy_client import ComfyClient
from app.config import UNBOUNDED_SCHEDULER_NODE_CLASS
from app.h3_workflow import build_prompt, sanitize_request


ROOT_DIR = Path(__file__).resolve().parents[1]


def request_data(steps: int) -> dict:
    return {
        "mode": "keyframes",
        "prompt": "A sampling step validation test.",
        "resolution": "0.2MP 16:9 - 608x352",
        "duration": 2,
        "steps": steps,
        "seed": 123,
    }


class SamplingStepTests(unittest.TestCase):
    def test_steps_above_comfy_native_limit_are_preserved(self) -> None:
        request = sanitize_request(request_data(10001))
        prompt = build_prompt(request, acceleration_mode="standard")

        self.assertEqual(request.steps, 10001)
        self.assertEqual(prompt["9"]["class_type"], UNBOUNDED_SCHEDULER_NODE_CLASS)
        self.assertEqual(prompt["9"]["inputs"]["steps"], 10001)

    def test_steps_below_minimum_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "steps 不能小于 4"):
            sanitize_request(request_data(3))

    def test_turbo_mode_remains_fixed_at_eight_steps(self) -> None:
        request = sanitize_request(request_data(10001))
        prompt = build_prompt(request, acceleration_mode="turbo_8step")

        self.assertEqual(prompt["9"]["inputs"]["steps"], 8)

    def test_web_step_input_has_no_maximum(self) -> None:
        class Inputs(HTMLParser):
            def __init__(self):
                super().__init__()
                self.steps = []

            def handle_starttag(self, tag, attrs):
                attributes = dict(attrs)
                if tag == 'input' and any(name in attributes.get('class', '').split()
                                          for name in ('steps-input', 'performance-default-steps')):
                    self.steps.append(attributes)

        for name in ('web/index.html', 'desktop-workbench/src/index.html'):
            parser = Inputs()
            parser.feed((ROOT_DIR / name).read_text(encoding='utf-8'))
            self.assertEqual(len(parser.steps), 2)
            for attributes in parser.steps:
                self.assertEqual(attributes['type'], 'number')
                self.assertEqual(attributes['min'], '4')
                self.assertEqual(attributes['step'], '1')
                self.assertNotIn('max', attributes)

    def test_custom_scheduler_schema_has_no_maximum(self) -> None:
        fake_samplers = types.ModuleType("comfy.samplers")
        fake_samplers.SCHEDULER_NAMES = ["simple"]
        fake_comfy = types.ModuleType("comfy")
        fake_comfy.samplers = fake_samplers
        fake_torch = types.ModuleType("torch")
        fake_torch.FloatTensor = lambda value: value
        path = ROOT_DIR / "comfy_extensions" / "minimax_unbounded_scheduler" / "__init__.py"
        spec = importlib.util.spec_from_file_location("test_unbounded_scheduler", path)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None

        with patch.dict(
            sys.modules,
            {"comfy": fake_comfy, "comfy.samplers": fake_samplers, "torch": fake_torch},
        ):
            spec.loader.exec_module(module)

        node = module.NODE_CLASS_MAPPINGS[UNBOUNDED_SCHEDULER_NODE_CLASS]
        step_options = node.INPUT_TYPES()["required"]["steps"][1]
        self.assertEqual(step_options["min"], 1)
        self.assertNotIn("max", step_options)

    def test_install_scripts_include_custom_scheduler(self) -> None:
        prepare_script = (ROOT_DIR / "scripts" / "prepare_env.ps1").read_text(
            encoding="utf-8"
        )
        cloud_script = (ROOT_DIR / "scripts" / "start_web_cloud.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn("minimax_unbounded_scheduler", prepare_script)
        self.assertIn("minimax_unbounded_scheduler", cloud_script)

    def test_health_check_requires_custom_scheduler(self) -> None:
        client = ComfyClient.__new__(ComfyClient)
        base_nodes = {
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
            )
        }
        client._get_json = lambda _path: base_nodes

        result = client.check_h3_nodes(acceleration_mode="standard")

        self.assertFalse(result["ok"])
        self.assertIn(UNBOUNDED_SCHEDULER_NODE_CLASS, result["missing"])
        self.assertFalse(result["unbounded_scheduler_ready"])


if __name__ == "__main__":
    unittest.main()
