"""深度质量合同：复刻意图不能隐式开启有损人物遮罩。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.clone_center import CloneManager


class CloneDepthQualityTests(unittest.TestCase):
    def test_depth_preserves_pixels_and_mask_requires_explicit_opt_in(self):
        for mode, mask, expected in [
            ("portrait", None, "professional"),
            ("portrait", False, "professional"),
            ("portrait", True, "person"),
            ("professional", True, "professional"),
        ]:
            with self.subTest(mode=mode, mask=mask), tempfile.TemporaryDirectory() as temp:
                manager = CloneManager(Mock(), lambda value: value, root=Path(temp))
                commands = []

                def run_command(task_id, command, env=None):
                    commands.append(command)
                    if "--output-dir" in command:
                        output = Path(command[command.index("--output-dir") + 1])
                        output.mkdir()
                        (output / "depth-preview.mp4").touch()
                    return {}

                try:
                    payload = {"source_id": "a" * 32, "start": 0, "end": 2, "depth_mode": mode}
                    if mask is not None:
                        payload["remove_background"] = mask
                    with patch.object(manager, "asset", return_value={"id": "a" * 32, "file": "source.mp4", "duration": 2}), \
                            patch("app.clone_center.prepare_depth", return_value={"command": ["python", "worker.py"], "env": {}, "ffmpeg": "ffmpeg"}), \
                            patch.object(manager.executor, "submit"), \
                            patch.object(manager, "run_command", side_effect=run_command), \
                            patch.object(manager, "gpu_work", side_effect=lambda _, callback: callback()):
                        task = manager.submit("depth", payload)
                        manager.run(task["id"])
                        self.assertEqual(manager.get(task["id"])["status"], "done")
                    clip, infer = commands
                    self.assertEqual(clip[clip.index("-vf") + 1], "fps=24")
                    self.assertEqual(clip[clip.index("-crf") + 1], "0")
                    self.assertEqual(infer[infer.index("--max-resolution") + 1], "-1")
                    self.assertEqual(infer[infer.index("--extraction-mode") + 1], expected)
                    self.assertEqual(infer[infer.index("--model") + 1], "vda_small_fp16_relative")
                finally:
                    manager.executor.shutdown(wait=True)

    def test_rejects_string_mask_values_instead_of_enabling_mask(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = CloneManager(Mock(), lambda value: value, root=Path(temp))
            try:
                with patch.object(manager, "asset", return_value={"duration": 2}):
                    with self.assertRaisesRegex(ValueError, "布尔"):
                        manager.submit("depth", {"source_id": "a" * 32, "start": 0, "end": 2,
                                                 "depth_mode": "portrait", "remove_background": "false"})
            finally:
                manager.executor.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()
