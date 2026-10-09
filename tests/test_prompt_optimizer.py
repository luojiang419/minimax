from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.prompt_optimizer import optimize_local_prompt, optimize_prompt
from app.server import app


KEYFRAME_PROMPT = """integrated_multimodal_description:
[Shot 1] A cat leans forward, then starts walking while the camera tracks right and settles beside the window.
overall_soundscape:
Soft footsteps and quiet room ambience.
non_diegetic_music:
N/A"""

REFERENCE_PROMPT = """subject_definitions:
<Subject 1> is the orange cat visible in <Picture 1>.
summary:
[reference generation] <Subject 1> walks toward the window.
retention_analysis:
<Subject 1>: fully_preserved — keep the visible orange coat and proportions from <Picture 1>.
<Picture 1>: fully_preserved — use the visible identity and appearance.
detailed_description:
[Shot 1] <Subject 1> shifts its weight, then walks forward while the camera tracks right and settles at the window.
overall_soundscape:
Soft footsteps and quiet room ambience.
non_diegetic_music:
N/A"""

REFERENCE_PLAN = {
    "asset_roles": [{
        "tag": "<Picture 1>", "role": "identity", "observed": "orange cat",
        "target_use": "preserve the cat",
    }],
    "subjects": [{"label": "<Subject 1>", "sources": ["<Picture 1>"], "identity": "orange cat"}],
    "task_types": ["reference generation"],
    "story_goal": "walk to window",
    "shot_plan": [{"start_seconds": 0, "action": "cat walks while camera tracks"}],
}


class PromptOptimizerTests(unittest.TestCase):
    def test_text_brief_compiles_to_h3_prompt(self) -> None:
        stages: list[str] = []

        def complete(stage: str, body: dict, multimodal: bool) -> str:
            stages.append(stage)
            self.assertTrue(multimodal)
            self.assertEqual(body["model"], "Qwen3-VL-4B-Q4_K_M")
            return KEYFRAME_PROMPT

        result = optimize_prompt({
            "prompt": "一只橘猫走到窗边",
            "mode": "keyframes",
            "duration": 5,
            "assets": "目标画幅与分辨率：0.2MP 16:9 - 608x352",
            "images": [],
            "videoFrames": [],
            "manifest": [],
        }, complete)

        self.assertEqual(result, {"prompt": KEYFRAME_PROMPT, "plan": {}})
        self.assertEqual(stages, ["generate"])

    def test_reference_image_is_planned_before_prompt_generation(self) -> None:
        stages: list[str] = []

        def complete(stage: str, body: dict, multimodal: bool) -> str:
            stages.append(stage)
            self.assertTrue(multimodal)
            if stage == "planning":
                image_items = [item for item in body["messages"][1]["content"] if item["type"] == "image_url"]
                self.assertEqual(len(image_items), 1)
                return f"```json\n{__import__('json').dumps(REFERENCE_PLAN)}\n```"
            return REFERENCE_PROMPT

        result = optimize_prompt({
            "prompt": "让图1的猫走到窗边",
            "mode": "references",
            "duration": 5,
            "assets": "<Picture 1> (Picture)：cat.png",
            "images": [{"tag": "<Picture 1>", "name": "cat.png", "dataUrl": "data:image/png;base64,AAAA"}],
            "videoFrames": [],
            "manifest": [{"id": "picture-1", "tag": "<Picture 1>", "kind": "Picture", "name": "cat.png"}],
        }, complete)

        self.assertEqual(result["prompt"], REFERENCE_PROMPT)
        self.assertEqual(result["plan"], REFERENCE_PLAN)
        self.assertEqual(stages, ["planning", "generate"])

    def test_reference_result_repairs_bare_sections_and_unknown_video_tag(self) -> None:
        malformed = """**subject_definitions**
<Subject 1> is the orange cat visible in <Picture 1>.
summary
[video editing] <Subject 1> walks toward the window using <Video 1>.
retention_analysis
<Subject 1>: fully_preserved — keep the orange coat from <Picture 1>.
<Picture 1>: fully_preserved — use the visible identity.
overall_soundscape
Soft footsteps.
detailed_description
[Shot 1] <Subject 1> leans forward, then walks while the camera tracks the described action from <Video 1>.
camera_note: tracking remains smooth.
non_diegetic_music
N/A"""
        stages: list[str] = []

        def complete(stage: str, _body: dict, _multimodal: bool) -> str:
            stages.append(stage)
            return __import__('json').dumps(REFERENCE_PLAN) if stage == "planning" else malformed

        result = optimize_prompt({
            "prompt": "让图1的猫走到窗边",
            "mode": "references",
            "duration": 5,
            "assets": "<Picture 1> (Picture)：cat.png",
            "images": [{"tag": "<Picture 1>", "name": "cat.png", "dataUrl": "data:image/png;base64,AAAA"}],
            "videoFrames": [],
            "manifest": [{"id": "picture-1", "tag": "<Picture 1>", "kind": "Picture", "name": "cat.png"}],
        }, complete)

        expected_headers = ["subject_definitions", "summary", "retention_analysis", "detailed_description", "overall_soundscape", "non_diegetic_music"]
        actual_headers = [line[:-1] for line in result["prompt"].splitlines() if line[:-1] in expected_headers and line.endswith(":")]
        self.assertEqual(actual_headers, expected_headers)
        self.assertNotIn("<Video 1>", result["prompt"])
        self.assertIn("the described motion", result["prompt"])
        self.assertIn("[reference generation]", result["prompt"])
        self.assertNotIn("[video editing]", result["prompt"])
        self.assertEqual(stages, ["planning", "generate"])

    def test_reference_planning_uses_safe_fallback_after_two_invalid_results(self) -> None:
        stages: list[str] = []

        def complete(stage: str, _body: dict, _multimodal: bool) -> str:
            stages.append(stage)
            return "{}" if stage.startswith("planning") else REFERENCE_PROMPT

        result = optimize_prompt({
            "prompt": "让图1的猫走到窗边",
            "mode": "references",
            "duration": 5,
            "assets": "<Picture 1> (Picture)：cat.png",
            "images": [{"tag": "<Picture 1>", "name": "cat.png", "dataUrl": "data:image/png;base64,AAAA"}],
            "videoFrames": [],
            "manifest": [{"id": "picture-1", "tag": "<Picture 1>", "kind": "Picture", "name": "cat.png"}],
        }, complete)

        self.assertTrue(result["plan"]["planning_fallback"])
        self.assertEqual(result["plan"]["asset_roles"][0]["tag"], "<Picture 1>")
        self.assertEqual(stages, ["planning", "planning-repair", "generate"])

    def test_invalid_model_prompt_uses_deterministic_h3_fallback(self) -> None:
        stages: list[str] = []

        def complete(stage: str, _body: dict, _multimodal: bool) -> str:
            stages.append(stage)
            if stage == "planning":
                return __import__('json').dumps(REFERENCE_PLAN)
            return "subject_definitions\n<Video 1> invented content without the other required fields"

        result = optimize_prompt({
            "prompt": "让图1的猫走到窗边",
            "mode": "references",
            "duration": 5,
            "assets": "<Picture 1> (Picture)：cat.png",
            "images": [{"tag": "<Picture 1>", "name": "cat.png", "dataUrl": "data:image/png;base64,AAAA"}],
            "videoFrames": [],
            "manifest": [{"id": "picture-1", "tag": "<Picture 1>", "kind": "Picture", "name": "cat.png"}],
        }, complete)

        self.assertTrue(result["plan"]["prompt_fallback"])
        self.assertIn("subject_definitions:", result["prompt"])
        self.assertIn("<Picture 1>", result["prompt"])
        self.assertNotIn("<Video 1>", result["prompt"])
        self.assertEqual(stages, ["planning", "generate", "prompt-repair"])

    def test_invalid_visual_payload_is_rejected_before_model_start(self) -> None:
        with self.assertRaisesRegex(ValueError, "参考图片数据无效"):
            optimize_prompt({
                "prompt": "猫走路", "mode": "keyframes", "duration": 5, "assets": "",
                "images": [{"tag": "<Picture 1>", "name": "cat.png", "dataUrl": "http://example.test/cat.png"}],
                "videoFrames": [], "manifest": [],
            }, lambda *_: KEYFRAME_PROMPT)

    def test_invalid_request_does_not_start_local_model(self) -> None:
        with patch("app.prompt_optimizer._local_qwen_server") as local_server:
            with self.assertRaisesRegex(ValueError, "模式无效"):
                optimize_local_prompt({"prompt": "猫走路"})
        local_server.assert_not_called()

    def test_text_only_job_removes_qwen_phantom_picture_reference(self) -> None:
        phantom = """For the target video, at 0.00 seconds into the target video, <Picture 1> is fully referenced.

integrated_multimodal_description:
[Shot 1] A cat starts walking as established by the reference, then the camera tracks right and settles at the window.
overall_soundscape:
Soft footsteps.
non_diegetic_music:
N/A"""
        result = optimize_prompt({
            "prompt": "一只猫走到窗边", "mode": "keyframes", "duration": 5, "assets": "",
            "images": [], "videoFrames": [], "manifest": [],
        }, lambda *_: phantom)
        self.assertTrue(result["prompt"].startswith("integrated_multimodal_description:"))
        self.assertNotIn("<Picture 1>", result["prompt"])
        self.assertIn("as described by the user", result["prompt"])


class PromptOptimizerApiTests(unittest.TestCase):
    def test_endpoint_returns_compiled_result(self) -> None:
        client = TestClient(app)
        expected = {"prompt": KEYFRAME_PROMPT, "plan": {}}
        with patch("app.server.optimize_local_prompt", return_value=expected) as optimize:
            response = client.post("/api/optimize-prompt", json={"prompt": "猫走路"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        optimize.assert_called_once_with({"prompt": "猫走路"})

    def test_endpoint_keeps_model_error_readable(self) -> None:
        client = TestClient(app)
        with patch("app.server.optimize_local_prompt", side_effect=ValueError("质检未通过")):
            response = client.post("/api/optimize-prompt", json={"prompt": "猫走路"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "质检未通过")


class WebPromptOptimizerStaticTests(unittest.TestCase):
    def test_web_submission_optimizes_and_preserves_original_brief(self) -> None:
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        script = (root / "web" / "app.js").read_text(encoding="utf-8")
        html = (root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('fetch("/api/optimize-prompt"', script)
        self.assertIn('body.append("prompt", compiled.prompt)', script)
        self.assertIn('body.append("user_brief", promptInput.value)', script)
        self.assertIn('body.append("prompt_plan", JSON.stringify(compiled.plan || {}))', script)
        self.assertIn("if (submitInFlight) return", script)
        self.assertIn("compiled.fingerprint !== promptCompileFingerprint()", script)
        self.assertIn("item.user_brief || item.prompt", script)
        self.assertIn('id="promptOptimizeState"', html)
        self.assertIn('id="compiledPrompt" hidden', html)


if __name__ == "__main__":
    unittest.main()
