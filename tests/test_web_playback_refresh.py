import unittest
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]


class WebPlaybackRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.javascript = (ROOT_DIR / "web" / "app.js").read_text(encoding="utf-8")

    def test_background_polling_preserves_selected_work(self) -> None:
        self.assertIn("const preserveWorkPlayback = isHistoryWorkPlaybackActive();", self.javascript)
        self.assertIn("if (!preserveWorkPlayback) updateJobTimer(data);", self.javascript)
        self.assertIn("if (isFollowed && !preserveWorkPlayback) showWaitingState(data);", self.javascript)

    def test_terminal_job_does_not_replace_or_hide_selected_work(self) -> None:
        self.assertEqual(self.javascript.count("if (isFollowed && !preserveWorkPlayback) {"), 2)
        self.assertIn('const backgroundPrefix = preserveWorkPlayback ? "后台任务 · " : "";', self.javascript)

    def test_new_generation_releases_selected_work(self) -> None:
        release_index = self.javascript.index('activeWorkOutput = "";', self.javascript.index("async function startGenerate"))
        waiting_index = self.javascript.index('showWaitingState({ status: "queued"', release_index)
        self.assertLess(release_index, waiting_index)


if __name__ == "__main__":
    unittest.main()
