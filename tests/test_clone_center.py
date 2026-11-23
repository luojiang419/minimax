from __future__ import annotations

import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from app.clone_center import (
    CloneManager,
    _closest_clone_resolution,
    _compatible_clone_resolution,
    _copy_h3_reference_image,
    _prepare_closeup_reference,
    install_routes,
    probe,
    prompt_for,
    validate_depth_controls,
    validate_interval,
    validate_picture_references,
    validate_supplement,
    validate_supplement_plan,
    validate_video_references,
)


class CloneContractTests(unittest.TestCase):
    def test_large_prepared_reference_is_compressed_before_h3_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "reference.png"
            Image.effect_noise((1024, 1024), 100).convert("RGB").save(source)
            with patch("app.clone_center.H3_REFERENCE_IMAGE_MAX_BYTES", 1024 * 1024):
                self.assertGreater(source.stat().st_size, 1024 * 1024)
                target = _copy_h3_reference_image(source, root / "h3-reference")
                self.assertEqual(target.suffix, ".jpg")
                self.assertLessEqual(target.stat().st_size, 1024 * 1024)
                with Image.open(target) as image:
                    image.verify()
                self.assertTrue(source.is_file())

    def test_closeup_reference_crops_verified_front_view(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "front.png"
            image = Image.new("RGB", (400, 1000), "white")
            image.paste((210, 30, 20), (80, 0, 320, 400))
            image.paste((20, 30, 210), (80, 400, 320, 1000))
            image.save(source)

            target = _prepare_closeup_reference(source, root / "detail.png")

            with Image.open(target) as detail:
                self.assertEqual(detail.size, (768, 768))
                red, _, blue = detail.resize((1, 1)).getpixel((0, 0))
                self.assertGreater(red, blue)

    def test_h3_reference_and_keyframe_modes_use_different_checkpoints(self):
        from app.config import DIFFUSION_MODEL, REFERENCE_DIFFUSION_MODEL
        from app.h3_workflow import build_prompt, sanitize_request

        base = {"prompt": "A person moves naturally.", "steps": 12}
        reference = build_prompt(
            sanitize_request(
                {**base, "mode": "references", "reference_images": ["ref.png"]}
            ),
            acceleration_mode="standard",
            nsfw_enabled=False,
        )
        keyframe = build_prompt(
            sanitize_request(base), acceleration_mode="standard", nsfw_enabled=False
        )
        self.assertEqual(
            reference["6"]["inputs"]["unet_name"], REFERENCE_DIFFUSION_MODEL
        )
        self.assertEqual(keyframe["6"]["inputs"]["unet_name"], DIFFUSION_MODEL)
        self.assertEqual(reference["9"]["inputs"]["scheduler"], "simple")

    def test_workbench_legacy_reference_model_reuses_fl2va_without_ref2va_lora(self):
        from app.config import DIFFUSION_MODEL, NSFW_LORA_MODEL
        from app.h3_workflow import build_prompt, sanitize_request

        request = sanitize_request({
            "mode": "references", "reference_model": "fl2va",
            "reference_images": ["ref.png"], "prompt": "A person moves naturally.",
        })
        prompt = build_prompt(request, acceleration_mode="standard", nsfw_enabled=True)
        self.assertEqual(prompt["6"]["inputs"]["unet_name"], DIFFUSION_MODEL)
        self.assertFalse(any(
            node.get("inputs", {}).get("lora_name") == NSFW_LORA_MODEL
            for node in prompt.values()
        ))
        with self.assertRaisesRegex(ValueError, "必须使用Ref2VA"):
            sanitize_request({
                "mode": "references", "reference_model": "fl2va",
                "reference_videos": ["source.mp4"], "control_video": "depth.mp4",
                "depth_control": True,
                "prompt": "A person moves naturally.",
            })

    def setUp(self):
        self.aux_patch = patch("app.clone_center.prepare_auxiliary")
        self.aux_patch.start()
        self.upscale_settings_patch = patch('app.clone_center.load_upscale_settings', return_value={'engine': 'realesrgan'})
        self.upscale_settings_patch.start()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.manager = CloneManager(Mock(), lambda x: x, root=self.root)
        self.depth = "a" * 32
        self.analysis = "b" * 32
        self.asset = "c" * 32
        self.manager.folder(self.asset).mkdir()
        (self.manager.folder(self.asset) / "asset.json").write_text(
            json.dumps({"id": self.asset, "kind": "image", "file": "image.png"})
        )
        self.manager.tasks[self.depth] = {
            "id": self.depth,
            "kind": "depth",
            "status": "done",
            "request": {"depth_mode": "portrait"},
            "result": {"duration": 2},
        }
        self.manager.tasks[self.analysis] = {
            "id": self.analysis,
            "kind": "analyze",
            "status": "done",
            "request": {"depth_id": self.depth},
            "result": {"frames": []},
        }
        self.payload = {
            "depth_id": self.depth,
            "people": [{"track_id": 1, "position": "left", "images": [self.asset]}],
            "upscale": False,
        }

    def tearDown(self):
        self.aux_patch.stop()
        self.upscale_settings_patch.stop()
        self.manager.executor.shutdown(wait=True, cancel_futures=True)
        self.temp.cleanup()

    def test_interval_rejects_nonfinite_and_out_of_source(self):
        for start, end in [
            (0, 1.9),
            (0, 15.1),
            (-1, 3),
            (float("nan"), 4),
            (0, float("inf")),
            (8, 11),
        ]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                validate_interval(start, end, 10)
        self.assertEqual(validate_interval(1, 3, 10), (1.0, 3.0))

    def test_region_requires_review_and_matching_source_snapshot(self):
        source = "d" * 32
        self.manager.folder(source).mkdir()
        (self.manager.folder(source) / "asset.json").write_text(json.dumps({
            "id": source, "kind": "video", "file": "source.mp4", "duration": 3, "width": 512, "height": 384, "rotation": 0,
        }))
        region_id = "e" * 32
        self.manager.tasks[region_id] = {"id": region_id, "kind": "region", "status": "done",
            "request": {"source_id": source, "start": 0, "end": 2, "regions": [{"start": 0, "end": 1, "box": [.2, .2, .5, .5], "fill": "auto"}]},
            "result": {"duration": 2, "missing_frames": 0}}
        request = {**copy.deepcopy(self.payload), "reference_mode": "region_video", "region_id": region_id}
        request.pop("depth_id")
        with self.assertRaisesRegex(ValueError, "确认"):
            self.manager.validate_generation(request)
        request["region_confirmed"] = True
        self.manager.validate_generation(request)
        self.assertEqual(request["input_contract"]["motion"], "region_source_reference")
        self.assertEqual(request["source_id"], source)
        request["end"] = 3
        with self.assertRaisesRegex(ValueError, "不匹配"):
            self.manager.validate_generation(request)
        request["end"] = 2
        self.manager.tasks[region_id]["result"]["missing_frames"] = 1
        with self.assertRaisesRegex(ValueError, "缺失帧"):
            self.manager.validate_generation(request)

    def test_depth_adjust_creates_new_result_from_original_raw_data(self):
        source = "d" * 32
        folder = self.manager.folder(source)
        folder.mkdir()
        (folder / "source.mp4").write_bytes(b"source")
        (folder / "asset.json").write_text(json.dumps({
            "id": source, "kind": "video", "file": "source.mp4", "duration": 8,
        }))
        original = self.manager.folder(self.depth)
        (original / "depth").mkdir(parents=True)
        (original / "clip.mp4").write_bytes(b"trimmed")
        (original / "depth/depth-relative-normalized.npz").write_bytes(b"raw")
        self.manager.tasks[self.depth]["request"] = {
            "source_id": source, "start": 1, "end": 4, "depth_mode": "portrait",
            "depth_model": "small", "remove_background": False,
        }
        with patch.object(self.manager.executor, "submit"):
            adjusted = self.manager.submit("depth", {
                "adjusted_from": self.depth, "controls": {"contrast": 125},
            })
        self.assertNotEqual(adjusted["id"], self.depth)
        self.assertEqual(adjusted["request"]["raw_depth_id"], self.depth)
        self.assertEqual(adjusted["request"]["controls"]["contrast"], 125)
        self.assertEqual(self.manager.get(self.depth)["request"].get("controls"), None)
        def run_command(task_id, command, _env):
            self.assertEqual(command[1], "postprocess")
            self.assertEqual(Path(command[command.index("--raw") + 1]), original / "depth/depth-relative-normalized.npz")
            Path(command[command.index("--output") + 1]).write_bytes(b"adjusted-video")
            return {"parameters": adjusted["request"]["controls"]}
        with patch("app.clone_center.prepare_depth", return_value={"env": {}, "command": ["worker"]}), \
                patch.object(self.manager, "run_command", side_effect=run_command):
            self.manager._run(adjusted["id"])
        result = self.manager.get(adjusted["id"])
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["result"]["video"], f'/api/clone/tasks/{adjusted["id"]}/media')
        self.assertEqual((self.manager.folder(adjusted["id"]) / "clip.mp4").read_bytes(), b"trimmed")
        self.assertEqual((self.manager.folder(adjusted["id"]) / "depth/depth-preview.mp4").read_bytes(), b"adjusted-video")
        request = {**self.payload, "depth_id": adjusted["id"], "analysis_id": self.analysis}
        self.manager.validate_generation(request)
        self.assertEqual(request["depth_id"], adjusted["id"])
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app = FastAPI()
        with patch("app.clone_center.CloneManager", return_value=self.manager):
            install_routes(app, Mock(), lambda x: x)
        adjusted_path = self.manager.folder(adjusted["id"]) / "depth/depth-preview.mp4"
        with patch("app.clone_center.cloud_reference_clip", return_value=adjusted_path) as transcode:
            response = TestClient(app).get(f'/api/clone/tasks/{adjusted["id"]}/cloud-depth')
        self.assertEqual(response.content, b"adjusted-video")
        transcode.assert_called_once_with(adjusted_path)

    def test_depth_adjust_rejects_invalid_controls(self):
        for controls in ({"near_point": 0}, {"contrast": float("nan")}, {"invert": "yes"}, {"unknown": 1}):
            with self.subTest(controls=controls), self.assertRaises(ValueError):
                validate_depth_controls(controls)

    def test_cloud_reference_uses_trimmed_source_clip(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        clip = self.manager.folder(self.depth) / 'clip.mp4'
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(b'video-test')
        app = FastAPI()
        with patch('app.clone_center.CloneManager', return_value=self.manager):
            install_routes(app, Mock(), lambda x: x)
        response = TestClient(app).get(f'/api/clone/tasks/{self.depth}/source')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'video-test')
        compact = clip.with_name('cloud-reference.mp4')
        compact.write_bytes(b'cloud-video-test')
        with patch('app.clone_center.cloud_reference_clip', return_value=compact) as transcode:
            cloud = TestClient(app).get(f'/api/clone/tasks/{self.depth}/source?cloud=true')
        self.assertEqual(cloud.status_code, 200)
        self.assertEqual(cloud.content, b'cloud-video-test')
        transcode.assert_called_once_with(clip)

    def test_multiple_images_map_to_one_subject_without_number_gaps(self):
        p = [
            {"position": "left", "images": ["a", "b"], "track_id": 3},
            {"position": "right", "images": ["c"], "track_id": 5},
        ]
        result = prompt_for(
            p,
            2,
            "professional",
            [{"time": 1, "people": [{"id": 5, "action": "raises a hand"}]}],
        )
        self.assertIn("<Picture 1>, <Picture 2>", result)
        self.assertIn("<Picture 3>", result)
        self.assertIn("<Subject 2> raises a hand", result)
        self.assertNotIn("<Picture 4>", result)

    def test_background_description_does_not_reintroduce_original_people_video(self):
        result = prompt_for(
            [
                {
                    "position": "left",
                    "images": ["target"],
                    "description": "a woman in a red jacket",
                }
            ],
            2,
            "professional",
            scene_description="A green lawn and yellow tent.",
        )
        self.assertIn("a woman in a red jacket", result)
        self.assertIn("green lawn and yellow tent", result)
        self.assertNotIn("<Video 2>", result)

    def test_task_is_snapshot_and_mutations_do_not_change_saved_request(self):
        with patch.object(self.manager.executor, "submit"):
            task = self.manager.submit("generate", self.payload)
        self.payload["people"][0]["position"] = "right"
        task["request"]["people"][0]["images"].clear()
        stored = self.manager.get(task["id"])
        self.assertEqual(stored["request"]["people"][0]["position"], "left")
        self.assertEqual(stored["request"]["people"][0]["images"], [self.asset])

    def test_direct_source_and_uploaded_depth_modes_validate_without_depth_task(self):
        source = "d" * 32
        folder = self.manager.folder(source)
        folder.mkdir()
        (folder / "source.mp4").write_bytes(b"video")
        (folder / "asset.json").write_text(json.dumps({
            "id": source, "kind": "video", "file": "source.mp4", "duration": 10,
            "width": 1920, "height": 1080, "rotation": 0,
        }))
        for mode in ("source_video", "depth_video"):
            with self.subTest(mode=mode):
                request = {
                    **copy.deepcopy(self.payload), "reference_mode": mode,
                    "source_id": source, "start": 1, "end": 5,
                    "depth_mode": "professional",
                }
                request.pop("depth_id")
                self.manager.validate_generation(request)
                self.assertEqual(request["reference_mode"], mode)
                self.assertEqual(request["generation_goal"], "reference" if mode == "source_video" else "replace")
                self.assertEqual(request["input_contract"]["source_rgb_to_generator"], mode == "source_video")
                self.assertEqual(request["input_contract"]["motion"], "semantic_reference" if mode == "source_video" else "depth_control")
                self.assertEqual(request["end"] - request["start"], 4)
                if mode == "source_video":
                    self.assertIn("follow <Video 1>'s visible action", request["prompt"])
                    self.assertNotIn("aligned depth-control sequence", request["prompt"])
                else:
                    self.assertIn("aligned depth-control sequence", request["prompt"])
                    self.assertNotIn("<Video 1>", request["prompt"])
                if mode == "source_video":
                    request["generation_goal"] = "replace"
                    with self.assertRaisesRegex(ValueError, "人物替换需要深度结构控制"):
                        self.manager.validate_generation(request)

    def test_generation_contract_is_derived_from_inputs_and_invalid_goal_rejected(self):
        request = {**copy.deepcopy(self.payload), "input_contract": {"source_rgb_to_generator": True}}
        self.manager.validate_generation(request)
        self.assertFalse(request["input_contract"]["source_rgb_to_generator"])
        self.assertEqual(request["generation_goal"], "replace")
        request["generation_goal"] = "invented"
        with self.assertRaisesRegex(ValueError, "克隆目标无效"):
            self.manager.validate_generation(request)

    def test_depth_strength_is_validated_and_reaches_workflow(self):
        from app.h3_workflow import build_prompt, sanitize_request

        request = sanitize_request({"mode": "references", "prompt": "Follow the depth motion.",
                                    "reference_images": ["person.png"], "depth_control": True,
                                    "control_video": "control.mp4", "control_strength": 1.5})
        graph = build_prompt(request, acceleration_mode="standard", nsfw_enabled=False)
        self.assertEqual(graph["502"]["inputs"]["strength"], 1.5)
        for invalid in (True, -1, 0, 2.1, float("nan"), "1.5"):
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, "控制力度"):
                self.manager.validate_generation({**copy.deepcopy(self.payload), "control_strength": invalid})

    def test_direct_source_generation_skips_depth_control_model(self):
        source = "d" * 32
        folder = self.manager.folder(source)
        folder.mkdir()
        (folder / "source.mp4").write_bytes(b"video")
        (folder / "asset.json").write_text(json.dumps({
            "id": source, "kind": "video", "file": "source.mp4", "duration": 10,
            "width": 1920, "height": 1080, "rotation": 0,
        }))
        (self.manager.folder(self.asset) / "image.png").write_bytes(b"image")
        request = {
            **copy.deepcopy(self.payload), "reference_mode": "source_video",
            "source_id": source, "start": 1, "end": 5,
            "depth_mode": "professional", "auto_prompt": False,
        }
        request.pop("depth_id")
        self.manager.jobs.create.side_effect = RuntimeError("test submission boundary")

        def fake_command(_task_id, command, _env=None):
            output = Path(command[-1])
            if output.suffix == ".mp4":
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"video")
            return {}

        with patch.object(self.manager.executor, "submit"), \
             patch.object(self.manager, "run_command", side_effect=fake_command), \
             patch("app.clone_center.COMFY_INPUT_DIR", self.root / "input"), \
             patch("app.clone_center.LOGGER.exception"), \
             patch("app.clone_control_runtime.prepare_control") as prepare_control:
            task = self.manager.submit("generate", request)
            self.manager.run(task["id"])
        prepare_control.assert_not_called()
        submitted = self.manager.jobs.create.call_args.args[0]
        self.assertFalse(submitted["depth_control"])
        self.assertEqual(submitted["duration"], 4)
        self.assertIn("-source.mp4", submitted["reference_videos"][0])

    def test_lightweight_skips_all_auxiliary_inference_and_retries_exact_prompt(self):
        from app.clone_supplement import split_prompt

        source = "d" * 32
        folder = self.manager.folder(source)
        folder.mkdir()
        (folder / "source.mp4").write_bytes(b"video")
        (folder / "asset.json").write_text(json.dumps({
            "id": source, "kind": "video", "file": "source.mp4", "duration": 10,
            "width": 1920, "height": 1080, "rotation": 0,
        }))
        (self.manager.folder(self.asset) / "image.png").write_bytes(b"image")
        request = {
            "reference_mode": "prompt_video", "source_id": source, "start": 1, "end": 5,
            "generation_goal": "replace", "auto_prompt": True, "upscale": False,
            "analysis_id": "nonexistent", "depth_id": "nonexistent", "region_id": "nonexistent",
            "people": [
                {"track_id": 1, "position": "left", "images": [self.asset, self.asset]},
                {"track_id": 2, "position": "right", "images": [self.asset]},
            ],
            "supplement": {"text": "保留墨镜，外套改为蓝色", "target": {"kind": "subject", "subject_index": 2, "track_id": 2}},
        }

        def fake_command(_task_id, command, _env=None):
            self.assertNotIn("clone_worker.py", " ".join(command))
            self.assertNotIn("clone_region_worker.py", " ".join(command))
            output = Path(command[-1])
            if output.suffix == ".mp4":
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"video")
            return {}

        self.manager.jobs.create.side_effect = RuntimeError("test submission boundary")
        with patch.object(self.manager.executor, "submit"), \
             patch.object(self.manager, "run_command", side_effect=fake_command), \
             patch("app.clone_center.COMFY_INPUT_DIR", self.root / "input"), \
             patch("app.clone_center.LOGGER.exception"), \
             patch("app.clone_center.prepare_auxiliary") as prepare, \
             patch("app.clone_control_runtime.prepare_control") as prepare_control:
            task = self.manager.submit("generate", request)
            self.manager.run(task["id"])
            prepare_control.assert_not_called()
            self.assertFalse(prepare.call_args.kwargs["qwen"])
            self.assertFalse(prepare.call_args.kwargs["upscale"])
            self.assertTrue(prepare.call_args.kwargs["reference"])
            submitted = self.manager.jobs.create.call_args.args[0]
            self.assertFalse(submitted["depth_control"])
            self.assertIsNone(submitted["control_video"])
            self.assertEqual(len(submitted["reference_videos"]), 1)
            self.assertEqual(len(submitted["reference_images"]), 3)
            self.assertEqual(len(split_prompt(submitted["prompt"])), 6)
            self.assertEqual(submitted["prompt"].count("保留墨镜，外套改为蓝色"), 1)
            self.assertIn("User instruction for <Subject 2>", submitted["prompt"])
            self.assertNotIn("Show exactly 2 person(s) per frame", submitted["prompt"])
            snapshot = self.manager.get(task["id"])["request"]
            self.assertFalse(snapshot["upscale"])
            self.assertFalse(snapshot["input_contract"]["auxiliary_models"])
            self.assertTrue(snapshot["input_contract"]["source_rgb_to_generator"])
            self.assertNotIn("analysis_id", snapshot)
            self.assertNotIn("region_id", snapshot)
            plan = json.loads((self.manager.folder(task["id"]) / "prompt-plan.json").read_text(encoding="utf-8"))
            self.assertEqual(plan["schema"], "clone.lightweight-prompt/v2")
            self.assertEqual(plan["prompt"], submitted["prompt"])
            retry = self.manager.submit("generate", {"retry_of": task["id"], "upscale": True})
            self.manager.run(retry["id"])
            self.assertEqual(self.manager.jobs.create.call_args.args[0]["prompt"], submitted["prompt"])
            self.assertTrue(self.manager.get(retry["id"])["request"]["upscale"])
            self.assertFalse(prepare.call_args.kwargs["qwen"])
            self.assertTrue(prepare.call_args.kwargs["upscale"])
            with self.assertRaisesRegex(ValueError, "无需人数解析"):
                self.manager.submit("analyze", request)

    def test_lightweight_upscale_runs_only_after_h3_completion(self):
        source = "d" * 32
        folder = self.manager.folder(source)
        folder.mkdir()
        (folder / "source.mp4").write_bytes(b"video")
        (folder / "asset.json").write_text(json.dumps({
            "id": source, "kind": "video", "file": "source.mp4", "duration": 4,
            "width": 512, "height": 384, "rotation": 0,
        }))
        (self.manager.folder(self.asset) / "image.png").write_bytes(b"image")
        output_dir = self.root / "outputs"
        output_dir.mkdir()
        self.manager.jobs.create.return_value = Mock(id="h3-completed")
        self.manager.jobs.get.return_value = Mock(
            status="done", message="done", progress=100, output="/outputs/raw.mp4",
            sampling_timing=None,
        )
        worker_commands = []

        def fake_command(_task_id, command, _env=None):
            if "clone_worker.py" in " ".join(command):
                self.assertEqual(command[-2], "upscale")
                self.manager.jobs.get.assert_called_with("h3-completed")
                args = json.loads(Path(command[-1]).read_text())
                self.assertTrue(Path(args["source"]).is_file())
                Path(args["output"]).write_bytes(b"upscaled")
                worker_commands.append(command)
                return {"device": "cuda"}
            self.assertNotIn("clone_region_worker.py", " ".join(command))
            output = Path(command[-1])
            if output.suffix == ".mp4":
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"video")
            return {}

        with patch.object(self.manager.executor, "submit"), \
             patch.object(self.manager, "run_command", side_effect=fake_command), \
             patch.object(self.manager, "gpu_work", side_effect=lambda _, fn: fn()), \
             patch("app.clone_center.COMFY_INPUT_DIR", self.root / "input"), \
             patch("app.clone_center.WEB_OUTPUT_DIR", output_dir), \
             patch("app.clone_center.prepare_auxiliary") as prepare, \
             patch("app.clone_control_runtime.prepare_control") as prepare_control:
            for enabled, engine in ((False, 'realesrgan'), (True, 'realesrgan'), (True, 'topaz')):
                with self.subTest(upscale=enabled, engine=engine), patch('app.clone_center.load_upscale_settings', return_value={
                    'engine': engine, 'topaz_path': 'D:/Topaz', 'topaz_model': 'prob-4',
                }):
                    task = self.manager.submit("generate", {
                        "reference_mode": "prompt_video", "source_id": source,
                        "start": 0, "end": 4, "people": self.payload["people"],
                        "upscale": enabled,
                    })
                    self.manager.run(task["id"])
                    completed = self.manager.get(task["id"])
                    self.assertEqual(completed["status"], "done", completed.get("message"))
                    self.assertEqual(prepare.call_args.kwargs["upscale"], enabled and engine == 'realesrgan')
                    self.assertFalse(prepare.call_args.kwargs["qwen"])
                    self.assertEqual("upscaled_video" in completed["result"], enabled)
                    if enabled:
                        self.assertEqual(completed["result"]["upscale_info"], {"device": "cuda"})
                        self.assertNotEqual(completed["result"]["original_video"], completed["result"]["video"])
                        worker_args = json.loads(Path(worker_commands[-1][-1]).read_text())
                        self.assertEqual(worker_args['upscale_settings']['engine'], engine)
                        if engine == 'topaz':
                            self.assertIn('-topaz-prob-4-2x.mp4', completed['result']['upscaled_video'])
            prepare_control.assert_not_called()
        self.assertEqual(len(worker_commands), 2)

    def test_lightweight_manual_prompt_keeps_six_sections_and_instruction_target(self):
        from app.clone_prompt_compiler import append_lightweight_instruction, compile_lightweight_prompt
        from app.clone_supplement import split_prompt

        plan = compile_lightweight_prompt(self.payload["people"], 2)
        prompt = append_lightweight_instruction(plan["prompt"], {"text": "蓝色外套", "target": {"kind": "all"}})
        sections = split_prompt(prompt)
        self.assertEqual(len(sections), 6)
        self.assertIn("蓝色外套", sections["detailed_description"])
        self.assertIn("<Video 1>: partially_preserved", sections["retention_analysis"])
        self.assertNotIn("depth-control", prompt)
        validate_picture_references(prompt, 1)
        validate_video_references(prompt, 1)
        with self.assertRaisesRegex(ValueError, "六段结构"):
            append_lightweight_instruction("invalid manual prompt", {"text": "蓝色外套"})

    def test_depth_modes_keep_control_video_out_of_semantic_references(self):
        (self.manager.folder(self.asset) / "image.png").write_bytes(b"image")
        depth_folder = self.manager.folder(self.depth)
        (depth_folder / "depth").mkdir(parents=True)
        (depth_folder / "clip.mp4").write_bytes(b"source-video")
        (depth_folder / "depth/depth-preview.mp4").write_bytes(b"depth-video")

        def fake_command(_task_id, command, _env=None):
            output = Path(command[-1])
            if output.suffix == ".mp4":
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"prepared-video")
            return {}

        self.manager.jobs.create.side_effect = RuntimeError("test submission boundary")
        self.manager.jobs._comfy._get_json.return_value = {
            "MiniMaxCloneDepthControlApply": {}
        }
        with patch.object(self.manager.executor, "submit"), \
             patch.object(self.manager, "run_command", side_effect=fake_command), \
             patch("app.clone_center.COMFY_INPUT_DIR", self.root / "input"), \
             patch("app.clone_center.LOGGER.exception"), \
             patch("app.clone_control_runtime.prepare_control"):
            extracted = self.manager.submit("generate", {
                **copy.deepcopy(self.payload), "auto_prompt": False,
            })
            self.manager.run(extracted["id"])

        submitted = self.manager.jobs.create.call_args.args[0]
        self.assertTrue(submitted["depth_control"])
        self.assertEqual(submitted["reference_videos"], [])
        self.assertIn("-control-depth.mp4", submitted["control_video"])

        source = "d" * 32
        source_folder = self.manager.folder(source)
        source_folder.mkdir()
        (source_folder / "source.mp4").write_bytes(b"depth-video")
        (source_folder / "asset.json").write_text(json.dumps({
            "id": source, "kind": "video", "file": "source.mp4", "duration": 10,
            "width": 1920, "height": 1080, "rotation": 0,
        }))
        self.manager.jobs.create.reset_mock()
        self.manager.jobs.create.side_effect = RuntimeError("test submission boundary")
        with patch.object(self.manager.executor, "submit"), \
             patch.object(self.manager, "run_command", side_effect=fake_command), \
             patch("app.clone_center.COMFY_INPUT_DIR", self.root / "input"), \
             patch("app.clone_center.LOGGER.exception"), \
             patch("app.clone_control_runtime.prepare_control"):
            direct_depth = self.manager.submit("generate", {
                **copy.deepcopy(self.payload), "reference_mode": "depth_video",
                "source_id": source, "start": 1, "end": 5,
                "depth_mode": "professional", "auto_prompt": False,
            })
            self.manager.run(direct_depth["id"])

        submitted = self.manager.jobs.create.call_args.args[0]
        self.assertTrue(submitted["depth_control"])
        self.assertEqual(submitted["reference_videos"], [])
        self.assertIn("-control-depth.mp4", submitted["control_video"])

    def test_direct_analysis_must_match_the_selected_source_interval(self):
        source = "d" * 32
        folder = self.manager.folder(source)
        folder.mkdir()
        (folder / "asset.json").write_text(json.dumps({
            "id": source, "kind": "video", "file": "source.mp4", "duration": 10,
        }))
        self.manager.tasks[self.analysis]["request"] = {
            "reference_mode": "source_video", "source_id": source, "start": 1.0, "end": 5.0,
        }
        request = {
            "reference_mode": "source_video", "source_id": source, "start": 1, "end": 5,
            "depth_mode": "professional", "analysis_id": self.analysis,
            "people": [
                {"track_id": 1, "position": "left", "images": [self.asset]},
                {"track_id": 2, "position": "right", "images": [self.asset]},
            ],
        }
        self.manager.validate_generation(request)
        request["end"] = 6
        with self.assertRaisesRegex(ValueError, "不匹配"):
            self.manager.validate_generation(request)

    def test_missing_auxiliary_models_are_prepared_inside_tasks(self):
        with patch.object(self.manager.executor, "submit"), \
             patch("app.clone_center.prepare_auxiliary") as prepare, \
             patch("app.clone_center.LOGGER.exception"):
            analysis = self.manager.submit("analyze", {"depth_id": self.depth})
            with patch.object(self.manager, "gpu_work", side_effect=RuntimeError("test boundary")):
                self.manager.run(analysis["id"])
            self.assertTrue(prepare.call_args.kwargs["qwen"])

            prepare.reset_mock()
            generation = self.manager.submit("generate", {**self.payload, "upscale": True, "auto_prompt": True})
            with patch("app.clone_control_runtime.prepare_control", side_effect=RuntimeError("test boundary")):
                self.manager.run(generation["id"])
            self.assertTrue(prepare.call_args.kwargs["qwen"])
            self.assertTrue(prepare.call_args.kwargs["upscale"])
            self.assertTrue(prepare.call_args.kwargs["reference"])

    def test_supplement_is_bound_to_the_current_subject_and_snapshotted(self):
        p = copy.deepcopy(self.payload)
        p["supplement"] = {
            "text": "只替换左侧人物，保留背景",
            "target": {"kind": "subject", "subject_index": 1, "track_id": 1},
        }
        with patch.object(self.manager.executor, "submit"):
            task = self.manager.submit("generate", p)
        stored = self.manager.get(task["id"])["request"]
        self.assertEqual(stored["supplement"]["target"]["subject_index"], 1)
        self.assertEqual(stored["supplement"]["text"], "只替换左侧人物，保留背景")
        p["supplement"]["text"] = "污染下一条"
        self.assertNotEqual(self.manager.get(task["id"])["request"]["supplement"]["text"], p["supplement"]["text"])

    def test_supplement_rejects_stale_subject_and_media_tags(self):
        with self.assertRaisesRegex(ValueError, "不匹配"):
            validate_supplement(
                {"text": "替换人物", "target": {"kind": "subject", "subject_index": 1, "track_id": 9}},
                self.payload["people"],
            )
        with self.assertRaisesRegex(ValueError, "素材标签"):
            validate_supplement({"text": "使用 <Picture 9>"}, self.payload["people"])

    def test_requeue_uses_server_snapshot_and_cannot_be_forged(self):
        with patch.object(self.manager.executor, "submit"):
            original = self.manager.submit("generate", self.payload)
            self.manager.update(original["id"], status="done")
            saved = self.manager.tasks[original["id"]]["request"]
            saved["compiled_snapshot"] = True
            saved["prompt"] = "immutable compiled prompt"
            saved["supplement_plan"] = {"source_text": "immutable plan"}
            retry = self.manager.submit("generate", {
                "retry_of": original["id"], "prompt": "tampered",
                "resolution": "0.2MP 4:3 - 512x384", "steps": 8,
            })
            self.assertEqual(retry["request"]["prompt"], "immutable compiled prompt")
            self.assertEqual(retry["request"]["supplement_plan"], saved["supplement_plan"])
            self.assertTrue(retry["request"]["_reuse_prompt"])
            self.assertEqual(retry["request"]["resolution"], "0.2MP 4:3 - 512x384")
            self.assertEqual(retry["request"]["steps"], 8)
            self.assertNotIn("requested_steps", retry["request"])
            self.assertNotIn("quality_adjustment", retry["request"])
            forged = self.manager.submit("generate", {**self.payload, "compiled_snapshot": True, "_reuse_prompt": True, "supplement_plan": {"untrusted": True}})
            self.assertNotIn("_reuse_prompt", forged["request"])
            self.assertNotIn("supplement_plan", forged["request"])

    def test_edited_generation_reuses_completed_depth_without_copying_old_request(self):
        second_image = "d" * 32
        self.manager.folder(second_image).mkdir()
        (self.manager.folder(second_image) / "asset.json").write_text(
            json.dumps({"id": second_image, "kind": "image", "file": "image.png"})
        )
        with patch.object(self.manager.executor, "submit"):
            original = self.manager.submit("generate", self.payload)
            self.manager.update(original["id"], status="done")
            edited = self.manager.submit("generate", {
                **copy.deepcopy(self.payload),
                "people": [{"track_id": 1, "position": "center", "images": [second_image]}],
                "steps": 16,
                "supplement": {"text": "换成红色外套", "target": {"kind": "all"}},
            })
        self.assertEqual(edited["request"]["depth_id"], self.depth)
        self.assertEqual(edited["request"]["people"][0]["images"], [second_image])
        self.assertEqual(edited["request"]["steps"], 16)
        self.assertNotIn("requested_steps", edited["request"])
        self.assertEqual(edited["request"]["supplement"]["text"], "换成红色外套")
        self.assertEqual(self.manager.get(original["id"])["request"]["people"][0]["images"], [self.asset])
        self.assertEqual(sum(task["kind"] == "depth" for task in self.manager.tasks.values()), 1)

    def test_low_step_settings_roundtrip_without_quality_override(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        with patch("app.clone_center.CloneManager", return_value=self.manager):
            install_routes(app, Mock(), lambda x: x)
        client = TestClient(app)
        settings = client.get('/api/clone/config').json()['settings']
        for steps in (4, 8, 12, 16):
            with self.subTest(steps=steps):
                settings['steps'] = steps
                self.assertEqual(client.post('/api/clone/settings', json=settings).status_code, 200)
                self.assertEqual(client.get('/api/clone/config').json()['settings']['steps'], steps)
                with patch.object(self.manager.executor, 'submit'):
                    task = self.manager.submit('generate', {**self.payload, 'steps':steps})
                self.assertEqual(task['request']['steps'], steps)
        settings['steps'] = 3
        self.assertEqual(client.post('/api/clone/settings', json=settings).status_code, 400)
        with self.assertRaisesRegex(ValueError, 'steps'):
            self.manager.submit('generate', {**self.payload, 'steps':3})

    def test_asset_metadata_is_available_for_editing_a_saved_task(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        with patch("app.clone_center.CloneManager", return_value=self.manager):
            install_routes(app, Mock(), lambda x: x)
        response = TestClient(app).get(f"/api/clone/assets/{self.asset}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], self.asset)
        self.assertEqual(response.json()["kind"], "image")

    def test_supplement_submission_boundary_and_requeue_do_not_retranslate(self):
        from app.clone_supplement import split_prompt

        p = copy.deepcopy(self.payload)
        p["auto_prompt"] = False
        p["prompt"] = prompt_for(p["people"], 2, "portrait")
        p["supplement"] = {"text": "保留参考图的人脸", "target": {"kind": "all"}}
        raw = {"status": "ready", "directives": [{"operation": "preserve", "scope": "subject", "subject_index": 1, "attribute": "preservation", "instruction_en": "Preserve the assigned reference face.", "preserve": ["face"], "confidence": .95}]}
        (self.manager.folder(self.asset) / "image.png").write_bytes(b"test reference")
        self.manager.jobs._comfy._get_json.return_value = {"MiniMaxCloneDepthControlApply": {}}
        # 截止真实H3提交接口，避免单元测试触发GPU视频生成。
        self.manager.jobs.create.side_effect = RuntimeError("test submission boundary")
        with patch.object(self.manager.executor, "submit"), patch("app.clone_control_runtime.prepare_control"), patch("app.clone_center.COMFY_INPUT_DIR", self.root), patch("app.clone_center.LOGGER.exception"), patch.object(self.manager, "gpu_work", side_effect=lambda _, fn: fn()), patch.object(self.manager, "run_command", return_value=raw) as command:
            task = self.manager.submit("generate", p)
            self.manager.run(task["id"])
            submitted = self.manager.jobs.create.call_args.args[0]["prompt"]
            self.assertEqual(len(split_prompt(submitted)), 6)
            self.assertIn("Preserve the assigned reference face", submitted)
            self.assertEqual(sum("translate-supplement" in call.args[1] for call in command.call_args_list), 1)
            command.reset_mock()
            retry = self.manager.submit("generate", {"retry_of": task["id"]})
            self.manager.run(retry["id"])
            self.assertEqual(self.manager.jobs.create.call_args.args[0]["prompt"], submitted)
            self.assertFalse(any("translate-supplement" in call.args[1] for call in command.call_args_list))

    def test_invalid_or_canceled_translation_never_submits_h3(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                p = {**copy.deepcopy(self.payload), "auto_prompt": False, "prompt": prompt_for(self.payload["people"], 2, "portrait"), "supplement": {"text": "保留脸"}}
                self.manager.jobs.create.reset_mock()
                self.manager.jobs._comfy._get_json.return_value = {"MiniMaxCloneDepthControlApply": {}}
                def translate(task_id, *args, cancel=cancel):
                    if cancel:
                        self.manager.cancel(task_id)
                    return {"status": "conflict", "directives": []}
                with patch.object(self.manager.executor, "submit"), patch("app.clone_control_runtime.prepare_control"), patch("app.clone_center.LOGGER.exception"), patch.object(self.manager, "gpu_work", side_effect=lambda _, fn: fn()), patch.object(self.manager, "run_command", side_effect=translate):
                    task = self.manager.submit("generate", p)
                    self.manager.run(task["id"])
                self.manager.jobs.create.assert_not_called()
                self.assertEqual(self.manager.get(task["id"])["status"], "canceled" if cancel else "error")

    def test_supplement_plan_rejects_tags_and_low_confidence(self):
        supplement = validate_supplement({"text": "保留背景"}, self.payload["people"])
        valid = validate_supplement_plan(
            {"status": "ready", "directives": [{"operation": "preserve", "scope": "environment", "subject_index": None, "attribute": "preservation", "instruction_en": "Preserve the background.", "preserve": ["background"], "confidence": 0.9}]},
            supplement,
            self.payload["people"],
        )
        self.assertEqual(valid["schema"], "clone.supplement/v2")
        with self.assertRaisesRegex(ValueError, "不够明确"):
            validate_supplement_plan(
                {"status": "ready", "directives": [{"operation": "preserve", "scope": "environment", "subject_index": None, "attribute": "preservation", "instruction_en": "Use <Picture 2>", "preserve": [], "confidence": 0.4}]},
                supplement,
                self.payload["people"],
            )

    def test_analysis_from_another_clip_is_rejected(self):
        p = copy.deepcopy(self.payload)
        p["analysis_id"] = self.analysis
        self.manager.tasks[self.analysis]["request"]["depth_id"] = "d" * 32
        with self.assertRaisesRegex(ValueError, "不匹配"):
            self.manager.validate_generation(p)

    def test_missing_images_and_duplicate_tracks_are_rejected(self):
        p = copy.deepcopy(self.payload)
        p["people"][0]["images"] = []
        with self.assertRaises(ValueError):
            self.manager.validate_generation(p)
        p = copy.deepcopy(self.payload)
        p["people"] *= 2
        p["analysis_id"] = self.analysis
        with self.assertRaisesRegex(ValueError, "不能重复"):
            self.manager.validate_generation(p)

    def test_total_reference_limit_is_enforced_before_queueing(self):
        p = copy.deepcopy(self.payload)
        p["people"][0]["images"] = [self.asset] * 10
        with self.assertRaisesRegex(ValueError, "9张"):
            self.manager.submit("generate", p)

    def test_prompt_cannot_reference_a_picture_that_was_not_submitted(self):
        validate_picture_references("Use <Picture 1> for identity.", 1)
        with self.assertRaisesRegex(ValueError, "Picture 2.*仅有 1 张"):
            validate_picture_references("Use <Picture 1>, <Picture 2> and <Picture 3>.", 1)

    def test_control_only_mode_cannot_expose_depth_as_semantic_video(self):
        validate_video_references("Use <Video 1> for motion.", 1)
        with self.assertRaisesRegex(ValueError, "Video 1.*0 个语义参考视频"):
            validate_video_references("Use <Video 1> for motion.", 0)

    def test_invalid_seed_is_rejected_before_queueing(self):
        p = copy.deepcopy(self.payload)
        p["seed"] = "invalid"
        with patch.object(self.manager.executor, "submit") as submit:
            with self.assertRaises(ValueError):
                self.manager.submit("generate", p)
        submit.assert_not_called()

    def test_long_depth_clone_keeps_selected_resolution_on_16gb_gpu(self):
        p = copy.deepcopy(self.payload)
        p["resolution"] = "0.3MP 3:4 - 480x640"
        self.manager.tasks[self.depth]["result"]["duration"] = 8.916666666666666
        with patch("app.clone_center._gpu_memory_total_gb", return_value=16.0):
            self.manager.validate_generation(p)
        self.assertEqual(p["resolution"], "0.3MP 3:4 - 480x640")
        self.assertNotIn("resolution_adjustment", p)

    def test_long_direct_source_clone_keeps_selected_resolution(self):
        source_id = "d" * 32
        self.manager.folder(source_id).mkdir()
        (self.manager.folder(source_id) / "asset.json").write_text(json.dumps({
            "id": source_id, "kind": "video", "file": "source.mp4", "duration": 20,
            "width": 1024, "height": 768, "rotation": 0,
        }))
        request = {
            **copy.deepcopy(self.payload), "reference_mode": "source_video",
            "source_id": source_id, "start": 0, "end": 13.6666666667,
            "depth_mode": "portrait", "resolution": "0.4MP 4:3 - 768x576",
        }
        request.pop("depth_id")
        with patch("app.clone_center._gpu_memory_total_gb", return_value=16.0):
            self.manager.validate_generation(request)
        self.assertEqual(request["resolution"], "0.4MP 4:3 - 768x576")
        self.assertNotIn("resolution_adjustment", request)

    def test_source_aspect_matches_named_h3_ratio_without_exact_pixel_match(self):
        cases = [
            (1920, 1080, "0.2MP 16:9 - 608x352"),
            (1080, 1920, "0.2MP 9:16 - 352x608"),
            (1000, 760, "0.2MP 4:3 - 512x384"),
            (900, 900, "0.2MP 1:1 - 448x448"),
            (1600, 700, "0.2MP 21:9 - 672x288"),
        ]
        for width, height, expected in cases:
            with self.subTest(size=(width, height)):
                selected, _ = _closest_clone_resolution(
                    width, height, "0.2MP 16:9 - 608x352"
                )
                self.assertEqual(selected, expected)
        selected, _ = _closest_clone_resolution(
            1080, 1920, "0.5MP 16:9 - 960x544"
        )
        self.assertEqual(selected, "0.5MP 9:16 - 544x960")

    def test_generation_corrects_wrong_aspect_without_vram_downgrade(self):
        source_id = "f" * 32
        self.manager.folder(source_id).mkdir()
        (self.manager.folder(source_id) / "asset.json").write_text(
            json.dumps({"id": source_id, "kind": "video", "file": "source.mp4",
                        "width": 1080, "height": 1920, "rotation": 0})
        )
        self.manager.tasks[self.depth]["request"]["source_id"] = source_id
        p = {**copy.deepcopy(self.payload), "resolution": "0.2MP 16:9 - 608x352"}
        with patch("app.clone_center._gpu_memory_total_gb", return_value=24.0):
            self.manager.validate_generation(p)
        self.assertEqual(p["requested_resolution"], "0.2MP 16:9 - 608x352")
        self.assertEqual(p["resolution"], "0.2MP 9:16 - 352x608")
        self.assertIn("9:16", p["resolution_adjustment"])
        self.assertEqual(
            _compatible_clone_resolution("0.4MP 16:9 - 864x480", 7, 16.0),
            "0.4MP 16:9 - 864x480",
        )

    def test_verified_six_second_depth_profiles_keep_requested_resolution(self):
        for label in (
            "0.4MP 16:9 - 864x480",
            "0.6MP 16:9 - 1056x608",
            "0.8MP 16:9 - 1216x672",
        ):
            with self.subTest(label=label):
                self.assertEqual(_compatible_clone_resolution(label, 6.04, 16.0), label)
                self.assertEqual(_compatible_clone_resolution(label, 7, 16.0), label)

    def test_probe_uses_display_orientation_for_rotated_video(self):
        ffprobe_output = {"streams": [{"width": 1920, "height": 1080,
                                        "avg_frame_rate": "24/1", "side_data_list": [{"rotation": -90}]}],
                          "format": {"duration": "3.0"}}
        with patch("app.clone_center.subprocess.run", return_value=Mock(stdout=json.dumps(ffprobe_output))):
            info = probe(Path("rotated.mp4"))
        self.assertEqual((info["width"], info["height"]), (1080, 1920))
        self.assertEqual(info["rotation"], -90)

    def test_probe_supports_ffprobe_without_stream_side_data_selector(self):
        def legacy_ffprobe(command, **_kwargs):
            if any('stream_side_data=' in value for value in command):
                raise subprocess.CalledProcessError(1, command, stderr="No match for section 'stream_side_data'")
            return Mock(stdout=json.dumps({'streams': [{'width': 1920, 'height': 1080,
                'avg_frame_rate': '24/1', 'tags': {'rotate': '90'}}], 'format': {'duration': '4.0'}}))

        with patch('app.clone_center.subprocess.run', side_effect=legacy_ffprobe):
            info = probe(Path('legacy-rotated.mp4'))
        self.assertEqual((info['width'], info['height'], info['rotation']), (1080, 1920, 90))
        self.assertEqual((info['duration'], info['fps']), (4.0, 24.0))

    def test_probe_failure_reports_stderr_and_timeout(self):
        with patch('app.clone_center.subprocess.run', side_effect=subprocess.CalledProcessError(
            1, ['ffprobe'], stderr='moov atom not found')), \
                self.assertRaisesRegex(ValueError, '无法读取参考视频：moov atom not found'):
            probe(Path('invalid.mp4'))
        with patch('app.clone_center.subprocess.run', side_effect=subprocess.TimeoutExpired(['ffprobe'], 30)), \
                self.assertRaisesRegex(ValueError, '读取参考视频信息超时'):
            probe(Path('slow.mp4'))

    def test_saved_video_without_rotation_metadata_is_reprobed(self):
        source_id = "f" * 32
        self.manager.folder(source_id).mkdir()
        (self.manager.folder(source_id) / "source.mp4").write_bytes(b"old video")
        (self.manager.folder(source_id) / "asset.json").write_text(
            json.dumps({"id": source_id, "kind": "video", "file": "source.mp4",
                        "width": 1920, "height": 1080})
        )
        self.manager.tasks[self.depth]["request"]["source_id"] = source_id
        p = {**copy.deepcopy(self.payload), "resolution": "0.2MP 16:9 - 608x352"}
        with patch("app.clone_center.probe", return_value={"width": 1080, "height": 1920,
                                                          "rotation": -90}), \
             patch("app.clone_center._gpu_memory_total_gb", return_value=24.0):
            self.manager.validate_generation(p)
        self.assertEqual(p["resolution"], "0.2MP 9:16 - 352x608")

    def test_long_depth_clone_keeps_selected_resolution_on_larger_gpu(self):
        p = copy.deepcopy(self.payload)
        p["resolution"] = "0.3MP 3:4 - 480x640"
        self.manager.tasks[self.depth]["result"]["duration"] = 8.916666666666666
        with patch("app.clone_center._gpu_memory_total_gb", return_value=24.0):
            self.manager.validate_generation(p)
        self.assertEqual(p["resolution"], "0.3MP 3:4 - 480x640")
        self.assertNotIn("resolution_adjustment", p)

    def test_cancel_is_terminal_and_cannot_be_overwritten_by_late_result(self):
        with patch.object(self.manager.executor, "submit"):
            t = self.manager.submit("generate", self.payload)
        self.manager.cancel(t["id"])
        self.manager.update(t["id"], status="done", result={"video": "bad"})
        self.assertEqual(self.manager.get(t["id"])["status"], "canceled")

    def test_task_lifecycle_works_when_record_writes_are_denied(self):
        with patch.object(self.manager.executor, "submit"), \
             patch.object(Path, "write_text", side_effect=PermissionError(5, "Access denied")), \
             patch.object(Path, "replace", side_effect=PermissionError(5, "Access denied")):
            task = self.manager.submit("generate", self.payload)
            id = task["id"]
            self.manager.update(id, status="running", percent=25, message="Working")
            self.assertEqual(self.manager.get(id)["percent"], 25)
            self.manager.cancel(id)
            self.manager.in_flight.discard(id)
            self.assertEqual(self.manager.cleanup_abnormal()["cleaned"], 1)
        self.assertFalse((self.manager.folder(id) / "task.json").exists())
        self.assertFalse((self.manager.folder(id) / "task.tmp").exists())

    def test_startup_imports_legacy_task_without_writing_it(self):
        folder = self.manager.folder("d" * 32)
        folder.mkdir()
        legacy = folder / "task.json"
        original = json.dumps({"id": "d" * 32, "kind": "depth", "status": "running", "created_at": 1})
        legacy.write_text(original, encoding="utf-8")
        with patch.object(Path, "replace", side_effect=PermissionError(5, "Access denied")), \
             patch.object(Path, "write_text", side_effect=PermissionError(5, "Access denied")):
            manager = CloneManager(Mock(), lambda x: x, root=self.root)
            try:
                self.assertEqual(manager.get("d" * 32)["status"], "error")
                self.assertIn("服务重启", manager.get("d" * 32)["message"])
            finally:
                manager.executor.shutdown()
        self.assertEqual(legacy.read_text(encoding="utf-8"), original)

    def test_cleanup_persists_removal_without_touching_legacy_files(self):
        output = self.root / "web"
        output.mkdir()
        (output / "healthy.mp4").write_bytes(b"video")
        (output / "empty.mp4").touch()
        fixtures = {
            "d" * 32: ("generate", "error", None),
            "e" * 32: ("generate", "canceled", None),
            "f" * 32: ("generate", "done", "/outputs/missing.mp4"),
            "0" * 32: ("generate", "done", "/outputs/empty.mp4"),
            "1" * 32: ("generate", "done", "/outputs/healthy.mp4"),
            "2" * 32: ("generate", "queued", None),
            "3" * 32: ("generate", "running", None),
            "4" * 32: ("depth", "error", None),
        }
        for id, (kind, status, video) in fixtures.items():
            task = {"id": id, "kind": kind, "status": status, "created_at": 1,
                    "result": {"video": video} if video else None}
            self.manager.tasks[id] = task
            folder = self.manager.folder(id)
            folder.mkdir()
            (folder / "task.json").write_text(json.dumps(task), encoding="utf-8")
        with patch("app.clone_center.WEB_OUTPUT_DIR", output):
            result = self.manager.cleanup_abnormal()
            self.assertEqual(result, {"cleaned": 4, "deferred": 0,
                                     "by_reason": {"error": 1, "canceled": 1, "missing_video": 2}})
            self.assertEqual(self.manager.cleanup_abnormal()["cleaned"], 0)
        self.assertFalse((self.root / ".cleanup-archive").exists())
        for id in fixtures:
            self.assertTrue((self.manager.folder(id) / "task.json").is_file())
        self.assertEqual(set(self.manager.tasks) & set(fixtures),
                         {"1" * 32, "2" * 32, "3" * 32, "4" * 32})
        self.assertTrue((output / "healthy.mp4").is_file())
        self.assertTrue((self.manager.folder(self.asset) / "asset.json").is_file())
        restarted = CloneManager(Mock(), lambda x: x, root=self.root)
        try:
            self.assertFalse(set(restarted.tasks) & {"d" * 32, "e" * 32, "f" * 32, "0" * 32})
            self.assertIn("1" * 32, restarted.tasks)
        finally:
            restarted.executor.shutdown(wait=True, cancel_futures=True)

    def test_cleanup_defers_canceled_task_until_worker_exits(self):
        id = "d" * 32
        task = {"id": id, "kind": "generate", "status": "canceled", "created_at": 1}
        self.manager.tasks[id] = task
        folder = self.manager.folder(id)
        folder.mkdir()
        (folder / "task.json").write_text(json.dumps(task), encoding="utf-8")
        self.manager.in_flight.add(id)
        self.assertEqual(self.manager.cleanup_abnormal()["deferred"], 1)
        self.assertIn(id, self.manager.tasks)
        with patch.object(self.manager, "_run"):
            self.manager.run(id)
        self.assertNotIn(id, self.manager.tasks)
        self.assertTrue((folder / "task.json").exists())

    def test_restart_restores_tasks_and_marks_interrupted_work(self):
        with patch.object(self.manager.executor, "submit"):
            t = self.manager.submit("generate", self.payload)
        other = CloneManager(Mock(), lambda x: x, root=self.root)
        try:
            task = other.get(t["id"])
            self.assertEqual(task["status"], "error")
            self.assertEqual(task["request"]["people"], self.payload["people"])
        finally:
            other.executor.shutdown()

    def test_restart_keeps_completed_depth_analysis_and_video_results(self):
        for kind in ("depth", "analyze", "generate"):
            with patch.object(self.manager.executor, "submit"):
                task = self.manager.submit("generate", self.payload)
            self.manager.update(task["id"], kind=kind, status="done",
                                result={"video": "/outputs/final.mp4", "duration": 2})
        other = CloneManager(Mock(), lambda x: x, root=self.root)
        try:
            for id in self.manager.in_flight:
                self.assertEqual(other.get(id), self.manager.get(id))
        finally:
            other.executor.shutdown()

    def test_failed_database_save_does_not_publish_unsaved_progress(self):
        before = self.manager.get(self.depth)
        with patch.object(self.manager.store, "save", side_effect=OSError("Disk full")):
            with self.assertRaisesRegex(OSError, "Disk full"):
                self.manager.update(self.depth, percent=75)
        self.assertEqual(self.manager.get(self.depth), before)

    def test_asset_ids_reject_path_traversal(self):
        for id in ["../secret", "a" * 31, "C:/secret"]:
            with self.assertRaises(ValueError):
                self.manager.folder(id)


if __name__ == "__main__":
    unittest.main()
