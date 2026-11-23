import unittest
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]


class WebVideoAspectRatioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.javascript = (ROOT_DIR / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT_DIR / "web" / "styles.css").read_text(encoding="utf-8")
        cls.html = (ROOT_DIR / "web" / "legacy.html").read_text(encoding="utf-8")

    def test_video_metadata_drives_css_aspect_ratio(self) -> None:
        self.assertIn('videoElement.videoWidth', self.javascript)
        self.assertIn('videoElement.videoHeight', self.javascript)
        self.assertIn('"--video-aspect-ratio"', self.javascript)
        self.assertIn('videoElement.addEventListener("loadedmetadata"', self.javascript)

    def test_output_video_uses_stage_aware_fit(self) -> None:
        self.assertIn('video.classList.toggle("video-fit-height", videoRatio < stageRatio)', self.javascript)
        self.assertIn('#video.video-fit-height', self.styles)
        self.assertIn('position: absolute;', self.styles)
        self.assertIn('aspect-ratio: var(--video-aspect-ratio, 16 / 9);', self.styles)

    def test_static_asset_version_includes_latest_web_bundle(self) -> None:
        self.assertIn('/assets/app.js?v=20261018-workbench', self.html)
        self.assertIn('/assets/workbench.css?v=20261018-workbench', self.html)


if __name__ == "__main__":
    unittest.main()
