from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.clone_center import CloneManager, install_routes
from app.clone_cloud_plan import compile_depth_plan, validate_manual_picture_labels


class CloudDepthPlanTests(unittest.TestCase):
    def test_compiler_keeps_media_tags_in_request_order(self):
        request = {
            "depth_id": "d" * 32, "background_image_id": "b" * 32,
            "scene_text": "场景图A是雨夜街道", "people": [
                {"images": ["1" * 32, "2" * 32]}, {"images": ["3" * 32]},
            ],
        }
        qwen = {"status": "ready", "scene_description_en": "A rain-soaked neon street.",
                "user_instruction_en": "Keep the street wet and luminous.",
                "qwen_context": {"prompt_tokens": 880, "completion_tokens": 183,
                                 "total_tokens": 1063, "limit": 4096}}
        plan = compile_depth_plan(request, qwen, 8)
        selected_plan = compile_depth_plan({**request, "output_duration": 7}, qwen, 8)
        self.assertIn("full-color 7-second video", selected_plan["prompt"])
        self.assertEqual([item["tag"] for item in plan["bindings"]],
                         ["<Picture 1>", "<Picture 2>", "<Picture 3>", "<Picture 4>", "<Video 1>"])
        self.assertEqual(plan["schema"], "clone.cloud-depth/v2")
        self.assertNotIn("<Video 2>", plan["prompt"])
        self.assertEqual(plan["people_image_ids"], ["1" * 32, "2" * 32, "3" * 32])
        self.assertIn("A rain-soaked neon street", plan["prompt"])
        self.assertIn("not a ControlNet depth input", plan["prompt"])
        self.assertEqual(plan["qwen_context"]["total_tokens"], 1063)
        with self.assertRaisesRegex(ValueError, "冲突"):
            validate_manual_picture_labels("图片1是场景", 3)
        validate_manual_picture_labels("图片4是场景", 3)
        with self.assertRaisesRegex(ValueError, "最多使用8张人物图"):
            compile_depth_plan({**request, "people": [{"images": [str(i) for i in range(9)]}]}, qwen, 8)
        with self.assertRaisesRegex(ValueError, "Qwen未能确认"):
            compile_depth_plan(request, {"status": "conflict"}, 8)

    def test_route_plans_before_cloud_submission(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manager = CloneManager(Mock(), lambda data: data, root=root)
            depth, person, background = (char * 32 for char in "abc")
            manager.tasks[depth] = {"id": depth, "kind": "depth", "status": "done", "result": {"duration": 8}}
            for asset_id, kind in ((person, "image"), (background, "image")):
                folder = manager.folder(asset_id)
                folder.mkdir()
                (folder / "asset.json").write_text(json.dumps({"id": asset_id, "kind": kind,
                    "file": "image.png"}))
            for relative in ("models/clone/qwen/Qwen3-VL-4B-Q4_K_M.gguf",
                             "models/clone/qwen/mmproj.gguf", "vendor/clone-llama/llama-server.exe"):
                file = root / relative
                file.parent.mkdir(parents=True, exist_ok=True)
                file.touch()
            app = FastAPI()
            response_line = json.dumps({"type": "result", "result": {"status": "ready",
                "scene_description_en": "A rainy street.", "user_instruction_en": "Use neon light."}})
            with patch("app.clone_center.CloneManager", return_value=manager), \
                 patch("app.clone_center.ROOT_DIR", root), \
                 patch("app.clone_center.InterProcessLock") as lock, \
                 patch("app.clone_center.subprocess.run", return_value=Mock(returncode=0, stdout=response_line)) as qwen:
                install_routes(app, Mock(), lambda data: data)
                result = TestClient(app).post("/api/clone/cloud-plan", json={
                    "reference_type": "depth", "depth_id": depth, "background_image_id": background,
                    "scene_text": "场景图A是雨夜街道", "people": [{"images": [person]}],
                })
                asset_path = manager.folder(background) / "asset.json"
                asset_path.write_text(json.dumps({"id": background, "kind": "video", "file": "source.mp4", "duration": 8}))
                rejected_video = TestClient(app).post("/api/clone/cloud-plan", json={
                    "reference_type": "depth", "depth_id": depth, "background_image_id": background,
                    "scene_text": "场景图A是雨夜街道", "people": [{"images": [person]}],
                })
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["bindings"][-2]["tag"], "<Picture 2>")
            self.assertEqual(result.json()["bindings"][-1]["tag"], "<Video 1>")
            self.assertEqual(qwen.call_count, 1)
            self.assertEqual(rejected_video.status_code, 400)
            self.assertTrue(lock.called)
            manager.executor.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    unittest.main()
