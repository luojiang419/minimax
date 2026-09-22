import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.clone_worker import frames


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
class CloneFrameSamplingTests(unittest.TestCase):
    def test_static_yuv_video_without_scene_changes_keeps_uniform_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "static.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=gray:s=608x352:r=24:d=2",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(source),
                ],
                check=True,
                capture_output=True,
            )
            samples = frames(source, root / "frames")
            self.assertEqual(len(samples), 6)
            self.assertTrue(all(p.is_file() for _, p in samples))
            self.assertEqual(samples[0][0], 0)
            self.assertGreater(samples[-1][0], 1.9)


if __name__ == "__main__":
    unittest.main()
