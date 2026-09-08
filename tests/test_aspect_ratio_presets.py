from __future__ import annotations

import unittest

from app.h3_workflow import build_prompt, sanitize_request


class AspectRatioPresetTests(unittest.TestCase):
    def test_all_base_aspect_ratios_reach_h3_workflow_dimensions(self) -> None:
        cases = {
            "0.2MP 21:9 - 672x288": (672, 288),
            "0.2MP 16:9 - 608x352": (608, 352),
            "0.2MP 4:3 - 512x384": (512, 384),
            "Square 512x512": (512, 512),
            "0.2MP 3:4 - 384x512": (384, 512),
            "0.2MP 9:16 - 352x608": (352, 608),
        }

        for resolution, expected in cases.items():
            with self.subTest(resolution=resolution):
                request = sanitize_request(
                    {
                        "mode": "keyframes",
                        "prompt": "A colored geometric shape rotates slowly.",
                        "resolution": resolution,
                        "duration": 3,
                        "steps": 8,
                        "seed": 123,
                    }
                )
                prompt = build_prompt(request, acceleration_mode="turbo_8step")

                self.assertEqual(
                    (
                        prompt["104"]["inputs"]["width"],
                        prompt["104"]["inputs"]["height"],
                    ),
                    expected,
                )
                self.assertEqual(prompt["9"]["inputs"]["steps"], 8)


if __name__ == "__main__":
    unittest.main()
