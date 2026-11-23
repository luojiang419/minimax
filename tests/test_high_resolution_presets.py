from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from app.h3_workflow import (
    HIGH_MEMORY_16_9_PRESETS,
    RESOLUTION_PRESETS,
    build_prompt,
    high_resolution_presets_enabled,
    sanitize_request,
)


class HighResolutionPresetTests(unittest.TestCase):
    def test_high_resolution_flag_is_explicit(self) -> None:
        with patch.dict(os.environ, {"MINIMAX_HIGH_RESOLUTION_PRESETS": "true"}):
            self.assertTrue(high_resolution_presets_enabled())
        with patch.dict(os.environ, {"MINIMAX_HIGH_RESOLUTION_PRESETS": "false"}):
            self.assertFalse(high_resolution_presets_enabled())

    def test_official_high_memory_sizes_are_multiples_of_32(self) -> None:
        self.assertEqual(HIGH_MEMORY_16_9_PRESETS["0.98MP 16:9 - 1344x768 (H3 原生上限)"], (1344, 768))
        self.assertEqual(HIGH_MEMORY_16_9_PRESETS["2.0MP 16:9 - 1920x1088 (高显存实验)"], (1920, 1088))
        for width, height in HIGH_MEMORY_16_9_PRESETS.values():
            self.assertEqual(width % 32, 0)
            self.assertEqual(height % 32, 0)

    def test_high_memory_preset_reaches_h3_prompt(self) -> None:
        name = "2.0MP 16:9 - 1920x1088 (高显存实验)"
        with patch.dict(RESOLUTION_PRESETS, HIGH_MEMORY_16_9_PRESETS):
            request = sanitize_request(
                {
                    "mode": "keyframes",
                    "prompt": "A high resolution cloud generation test.",
                    "resolution": name,
                    "duration": 2,
                    "steps": 8,
                    "seed": 123,
                }
            )
            prompt = build_prompt(request, use_sage_attention=False)

        self.assertEqual(prompt["104"]["inputs"]["width"], 1920)
        self.assertEqual(prompt["104"]["inputs"]["height"], 1088)


if __name__ == "__main__":
    unittest.main()
