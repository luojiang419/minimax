import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.comfy_client import ComfyClient, ComfyError


class CloneOutputSelectionTests(unittest.TestCase):
    def test_task_history_wins_over_unrelated_newer_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "comfy"
            source.mkdir()
            out = root / "web"
            (source / "correct.mp4").write_bytes(b"correct")
            (source / "newer.mp4").write_bytes(b"wrong")
            client = ComfyClient()
            client._get_json = lambda _: {
                "job": {
                    "outputs": {
                        "92": {
                            "images": [
                                {
                                    "filename": "correct.mp4",
                                    "subfolder": "",
                                    "type": "output",
                                }
                            ]
                        }
                    }
                }
            }
            with (
                patch("app.comfy_client.COMFY_OUTPUT_DIR", source),
                patch("app.comfy_client.WEB_OUTPUT_DIR", out),
            ):
                path = client._copy_latest_video("job", 0)
            self.assertEqual(path.read_bytes(), b"correct")

    def test_invalid_history_path_cannot_escape_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = ComfyClient()
            client._get_json = lambda _: {
                "job": {
                    "outputs": {
                        "92": {
                            "images": [{"filename": "../private.mp4", "type": "output"}]
                        }
                    }
                }
            }
            with (
                patch("app.comfy_client.COMFY_OUTPUT_DIR", Path(tmp) / "comfy"),
                patch("app.comfy_client.WEB_OUTPUT_DIR", Path(tmp) / "web"),
                self.assertRaises(ComfyError),
            ):
                client._copy_latest_video("job", 0)


if __name__ == "__main__":
    unittest.main()
