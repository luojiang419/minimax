import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.clone_worker import frames


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
class CloneFrameSamplingTests(unittest.TestCase):
    def test_scene_sampling_keeps_cuts_after_the_first_six(self):
        import cv2
        import numpy as np

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "cuts.mp4"
            writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"mp4v"), 24, (128, 96))
            for index in range(10):
                frame = np.full((96, 128, 3), 255 if index % 2 else 0, dtype=np.uint8)
                for _ in range(12):
                    writer.write(frame)
            writer.release()
            samples = frames(source, root / "frames")
            cuts = [time for time, path in samples if path.name.startswith("scene-")]
            self.assertEqual(len(cuts), 9)
            self.assertAlmostEqual(cuts[-1], 4.5, places=3)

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
