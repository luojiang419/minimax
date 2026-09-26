"""用真实后处理器验证调参视频可编码并被下游读取。"""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "tools/clone_depth/worker/main.py"


def test_adjusted_depth_video_is_playable(tmp_path):
    raw = tmp_path / "depth-relative-normalized.npz"
    depth = np.linspace(0, 1, 64 * 64, dtype=np.float16).reshape(64, 64)
    np.savez_compressed(raw, depths=np.stack([depth] * 6), fps=np.float32(24))
    output = tmp_path / "adjusted.mp4"
    result = subprocess.run([
        sys.executable, str(WORKER), "postprocess", "--raw", str(raw),
        "--output", str(output), "--params-json", json.dumps({
            "far_point": 10, "near_point": 90, "midtone": 15,
            "contrast": 135, "brightness": 5, "smooth": 0, "invert": False,
        }),
    ], capture_output=True, text=True, check=True)
    assert output.is_file() and output.stat().st_size > 0
    assert '"type": "result"' in result.stdout
    probe = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,nb_frames", "-of", "json", str(output),
    ], capture_output=True, text=True, check=True)
    stream = json.loads(probe.stdout)["streams"][0]
    assert (stream["width"], stream["height"], stream["nb_frames"]) == (64, 64, "6")
