import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WebGenerationProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "legacy.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_waiting_panel_contains_prompt_preparation_and_generation_steps(self) -> None:
        self.assertEqual(self.html.count("data-progress-step="), 7)
        self.assertIn('data-progress-step="prompt"', self.html)
        for label in ("进入队列", "准备模型", "理解素材", "生成视频", "解码音画", "合成保存"):
            self.assertIn(label, self.html)
        self.assertIn('id="generationDetail"', self.html)
        self.assertIn('id="generationNext"', self.html)
        self.assertNotIn("waiting-placeholder", self.html)

    def test_real_backend_messages_are_mapped_to_stages(self) -> None:
        self.assertIn("function generationNodeInfo(node)", self.script)
        self.assertIn("function classifyGenerationStage(data)", self.script)
        self.assertIn("参考画面编码|参考音频编码|文本与多模态编码", self.script)
        self.assertIn("[10, 23].includes(number)", self.script)
        self.assertIn("[91, 92].includes(number)", self.script)
        self.assertIn("Math.max(previous, result.index)", self.script)

    def test_percentage_is_only_shown_for_real_stage_progress(self) -> None:
        self.assertIn("function actualGenerationProgress(data, stageIndex)", self.script)
        self.assertIn("后端真实进度", self.script)
        self.assertIn("不估算虚假百分比", self.script)
        self.assertIn('setTimeout(() => pollJob(jobId), 2000)', self.script)

    def test_progress_layout_supports_desktop_and_mobile(self) -> None:
        self.assertIn(".generation-progress-track.is-indeterminate i", self.styles)
        self.assertIn(".generation-steps li.is-active", self.styles)
        self.assertIn(".generation-steps small", self.styles)
        self.assertIn(".work-stage-track", self.styles)


if __name__ == "__main__":
    unittest.main()
