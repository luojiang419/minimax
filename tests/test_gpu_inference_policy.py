"""兼容显卡运行时异常时，不把深度和超分任务悄悄转到 CPU。"""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from app.clone_worker import upscale
from tools.clone_depth.worker.models import infer_depths


class GpuInferencePolicyTests(unittest.TestCase):
    def test_upscale_rejects_unavailable_cuda_before_loading_model(self):
        with patch.dict(os.environ, {"MINIMAX_ALLOW_CPU_INFERENCE": ""}), patch("torch.cuda.is_available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "不会自动回退到 CPU"):
                upscale({"source": "unused.mp4", "output": "unused-2x.mp4"})

    def test_depth_rejects_unavailable_cuda_before_loading_model(self):
        with patch.dict(os.environ, {"MINIMAX_ALLOW_CPU_INFERENCE": ""}), patch("torch.cuda.is_available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "不会自动回退到 CPU"):
                infer_depths(Path("unused"), "vda_small_fp16_relative", None, 24, 322, lambda *_: None)


if __name__ == "__main__":
    unittest.main()
