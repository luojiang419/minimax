"""缺件补齐、下载续传、归档安装和模型快照回归。"""

import hashlib
import io
import importlib.util
import json
import os
import marshal
import struct
import tempfile
import threading
import unittest
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import clone_depth_runtime as runtime
from app.clone_center import CloneManager, install_routes

ROOT = Path(__file__).resolve().parents[1]


def spec(data):
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = b"download-fixture" * 1000
        self.requests = []
        self.ignore_range = False
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                header = self.headers.get("Range")
                fixture.requests.append(header)
                start = int(header.split("=")[1].split("-")[0]) if header and not fixture.ignore_range else 0
                self.send_response(206 if header and not fixture.ignore_range else 200)
                if header and not fixture.ignore_range:
                    self.send_header("Content-Range", f"bytes {start}-{len(fixture.data)-1}/{len(fixture.data)}")
                self.end_headers()
                self.wfile.write(fixture.data[start:])

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/asset"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def test_resume_and_existing_file_does_not_redownload(self):
        target = self.root / "model.pth"
        target.with_suffix(".pth.part").write_bytes(self.data[:137])
        runtime.download_verified([self.url], target, spec(self.data))
        self.assertEqual(self.requests, ["bytes=137-"])
        self.assertEqual(target.read_bytes(), self.data)
        runtime.download_verified([self.url], target, spec(self.data))
        self.assertEqual(len(self.requests), 1)

    def test_server_ignoring_range_restarts_instead_of_appending(self):
        self.ignore_range = True
        target = self.root / "asset"
        target.with_name("asset.part").write_bytes(b"broken prefix")
        runtime.download_verified([self.url], target, spec(self.data))
        self.assertEqual(target.read_bytes(), self.data)

    def test_corrupt_existing_file_is_redownloaded_automatically(self):
        target = self.root / "asset"
        target.write_bytes(b"x" * len(self.data))
        messages = []
        runtime.download_verified([self.url], target, spec(self.data), lambda _, message: messages.append(message))
        self.assertEqual(target.read_bytes(), self.data)
        self.assertEqual(self.requests, [None])
        self.assertTrue(any("自动重新下载" in message for message in messages))

    def test_corrupt_partial_recovers_and_bad_download_cannot_replace_target(self):
        target = self.root / "asset"
        target.with_name("asset.part").write_bytes(b"bad-prefix")
        runtime.download_verified([self.url], target, spec(self.data))
        self.assertEqual(target.read_bytes(), self.data)
        original = target.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "校验"):
            runtime.download_verified([self.url], target, spec(b"x" * len(self.data)))
        self.assertEqual(target.read_bytes(), original)

    def test_cancel_preserves_partial_and_next_attempt_resumes(self):
        self.data = b"x" * (3 * 1024 * 1024)
        canceled = False

        def progress(_, message):
            nonlocal canceled
            if "魔搭下载" in message:
                canceled = True

        target = self.root / "asset"
        with self.assertRaises(InterruptedError):
            runtime.download_verified([self.url], target, spec(self.data), progress, lambda: canceled)
        self.assertFalse(target.exists())
        self.assertGreater(target.with_name("asset.part").stat().st_size, 0)
        runtime.download_verified([self.url], target, spec(self.data))
        self.assertEqual(target.read_bytes(), self.data)


class RuntimeTests(unittest.TestCase):
    def test_frozen_dependencies_adapt_without_executing_old_worker(self):
        from tools.clone_depth.runtime_adapter import unpack_dependencies

        code = zlib.compress(marshal.dumps(compile("answer = 42", "fixture.py", "exec")))
        table = marshal.dumps({
            "fixture": (0, 12, len(code)),
            "rich._unicode_data.unicode10-0-0": (0, 12, len(code)),
        })
        pyz = b"PYZ\0" + importlib.util.MAGIC_NUMBER + struct.pack("!I", 12 + len(code)) + code + table
        toc = struct.pack("!IIIIBc", 26, 0, len(pyz), len(pyz), 0, b"z") + b"PYZ.pyz\0"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            executable = root / "worker.exe"
            cookie = struct.pack("!8sIIII64s", b"MEI\x0c\x0b\x0a\x0b\x0e", len(pyz) + len(toc) + 88, len(pyz), len(toc), 312, b"python312.dll")
            executable.write_bytes(b"MZfixture" + pyz + toc + cookie)
            unpack_dependencies(executable, root / "deps")
            namespace = {}
            exec(marshal.loads((root / "deps/fixture.pyc").read_bytes()[16:]), namespace)
            self.assertEqual(namespace["answer"], 42)
            self.assertTrue((root / "deps/rich/_unicode_data/unicode10-0-0.pyc").is_file())
            with self.assertRaises(InterruptedError):
                unpack_dependencies(executable, root / "canceled", lambda: True)

    def test_gpu_variants_and_cpu_requires_explicit_opt_in(self):
        manifest = json.loads((ROOT / "scripts/clone-depth-runtime.json").read_text(encoding="utf-8"))
        with patch.object(runtime.platform, "system", return_value="Windows"), patch.object(runtime.platform, "machine", return_value="AMD64"), patch.dict(os.environ, {"MINIMAX_ALLOW_CPU_INFERENCE": ""}):
            for capability, driver, expected in [(7.5, (580, 1), "cuda126"), (8.6, (580, 1), "cuda126"), (8.9, (580, 1), "cuda126"), (12.0, (580, 1), "cuda128")]:
                variant = runtime.select_variant(manifest, [{"capability": capability, "memory": 16 * 1024**3, "driver": driver}])
                self.assertTrue(variant["id"].endswith(expected))
            with self.assertRaisesRegex(RuntimeError, "驱动版本"):
                runtime.select_variant(manifest, [{"capability": 8.9, "memory": 16 * 1024**3, "driver": (550, 0)}])
            with self.assertRaisesRegex(RuntimeError, "未检测到"):
                runtime.select_variant(manifest, [])
        with patch.object(runtime.platform, "system", return_value="Windows"), patch.object(runtime.platform, "machine", return_value="AMD64"), patch.dict(os.environ, {"MINIMAX_ALLOW_CPU_INFERENCE": "1"}):
            self.assertTrue(runtime.select_variant(manifest, [])["id"].endswith("cpu"))

    def test_zip_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "bad.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("../escape.dll", b"bad")
            with self.assertRaisesRegex(ValueError, "非法"):
                runtime.safe_extract(archive, root / "install", lambda *_: None, lambda: False)
            self.assertFalse((root / "escape.dll").exists())

    def test_missing_runtime_and_selected_model_are_prepared_without_other_models(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "scripts").mkdir()
            for name in ("clone-models.json", "clone-depth-runtime.json"):
                (root / "scripts" / name).write_bytes((ROOT / "scripts" / name).read_bytes())
            downloaded = []

            def download(urls, target, *_):
                downloaded.append(target.name)
                return target

            variant = {"id": "windows-x86_64-cpu", "constraints": {"accelerator": "cpu"}}
            with patch.object(runtime, "download_verified", side_effect=download), patch.object(runtime, "source_runtime", return_value=None), \
                    patch.object(runtime, "select_variant", return_value=variant), patch.object(runtime, "install_runtime", return_value=root / "installed") as install:
                prepared = runtime.prepare_depth(root, "base")
            self.assertEqual(downloaded, ["video_depth_anything_vitb.pth"])
            self.assertIn("-S", prepared["command"])
            install.assert_called_once()

    def test_quality_person_mask_downloads_birefnet_without_switching_depth_model(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "scripts").mkdir()
            for name in ("clone-models.json", "clone-depth-runtime.json"):
                (root / "scripts" / name).write_bytes((ROOT / "scripts" / name).read_bytes())
            downloaded = []

            def download(_urls, target, *_args):
                downloaded.append(target.name)
                return target

            source = {"command": ["python", "worker.py"], "sources": root, "bin": root, "mode": "python"}
            with patch.object(runtime, "download_verified", side_effect=download), \
                    patch.object(runtime, "source_runtime", return_value=source), \
                    patch.object(runtime, "prepare_quality_dependencies", return_value=root / "deps"):
                prepared = runtime.prepare_depth(root, "small", True, person_mask_model="quality")
            self.assertEqual(downloaded, ["video_depth_anything_vits.pth", "BiRefNet_config.py",
                                          "birefnet.py", "config.json", "model.safetensors"])
            self.assertNotIn("human_segmentation_pphumanseg_2023mar.onnx", downloaded)
            self.assertTrue(prepared["env"]["PYTHONPATH"].startswith(str(root / "deps")))

    def test_quality_dependencies_are_installed_once_and_used_immediately(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "deps.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("quality-deps.json", json.dumps({"schema": 1, "python": "3.12", "platform": "win_amd64"}))
                for name in ("timm", "transformers", "safetensors", "tokenizers"):
                    bundle.writestr(f"{name}/__init__.py", "")
            info = {"version": "fixture", "urls": ["https://modelscope.cn/fixture"], **spec(archive.read_bytes())}
            manifest = {"quality_python_dependencies": info}
            with patch.object(runtime, "download_verified", return_value=archive) as download, \
                    patch.object(runtime.subprocess, "run", return_value=Mock(returncode=0, stderr="")) as preflight:
                installed = runtime.prepare_quality_dependencies(root, manifest, lambda *_: None, lambda: False)
                self.assertTrue((installed / "ready.json").is_file())
                self.assertEqual(runtime.prepare_quality_dependencies(root, manifest, lambda *_: None, lambda: False), installed)
                download.assert_called_once()
                preflight.assert_called_once()

    def test_quality_person_mask_never_falls_back_to_lite_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "scripts").mkdir()
            for name in ("clone-models.json", "clone-depth-runtime.json"):
                (root / "scripts" / name).write_bytes((ROOT / "scripts" / name).read_bytes())
            with patch.object(runtime, "source_runtime", return_value=None), \
                    patch.object(runtime, "select_variant", return_value={"id": "cuda"}):
                with self.assertRaisesRegex(RuntimeError, "quality 人物分割需要"):
                    runtime.prepare_depth(root, "small", True, person_mask_model="quality")

    def test_chunk_install_is_checked_before_ready_and_reused(self):
        data = io.BytesIO()
        files = ["runtime/video-depth-worker/video-depth-worker.exe", "runtime/sources/video-depth-anything/video_depth_anything/video_depth.py", "runtime/bin/ffmpeg.exe", "runtime/bin/ffprobe.exe"]
        with zipfile.ZipFile(data, "w") as bundle:
            for name in files:
                bundle.writestr(name, b"fixture")
        archive = data.getvalue()
        blocks = [archive[:100], archive[100:]]
        packages = [{"id": str(i), "file": f"part-{i}.bin", "domestic_url": "https://modelscope.cn/test", **spec(block)} for i, block in enumerate(blocks)]
        variant = {"id": "fixture", "required_paths": files, "packages": ["0", "1"], "command": [files[0]], "assemble_archive": spec(archive)}
        manifest = {"version": "test", "packages": packages}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            def download(_, target, expected, *__):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(next(block for block in blocks if spec(block) == expected or spec(block)["sha256"] == expected["sha256"]))
                return target

            def unpack(_, internal, __):
                (internal / "numpy").mkdir(parents=True)
                (internal / "numpy/__init__.pyc").touch()

            with patch.object(runtime, "download_verified", side_effect=download) as downloader, patch("tools.clone_depth.runtime_adapter.unpack_dependencies", side_effect=unpack):
                installed = runtime.install_runtime(root, manifest, variant, lambda *_: None, lambda: False)
                self.assertTrue((installed / "ready.json").is_file())
                runtime.install_runtime(root, manifest, variant, lambda *_: None, lambda: False)
                self.assertEqual(downloader.call_count, 2)


class SettingsTests(unittest.TestCase):
    def test_legacy_low_quality_source_mode_migrates_once_to_recommended_pipeline(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = CloneManager(Mock(), lambda value: value, root=Path(temp))
            manager.settings_path.write_text(json.dumps({
                "reference_mode": "source_video", "depth_mode": "portrait",
                "depth_model": "small", "resolution": "0.2MP 16:9 - 608x352",
                "upscale": True, "steps": 8, "seed": "",
            }), encoding="utf-8")
            app = FastAPI()
            with patch("app.clone_center.CloneManager", return_value=manager):
                install_routes(app, Mock(), Mock())
            try:
                client = TestClient(app)
                settings = client.get("/api/clone/config").json()["settings"]
                self.assertEqual(settings["reference_mode"], "extracted_depth")
                self.assertEqual(settings["steps"], 20)
                settings["reference_mode"] = "source_video"
                self.assertEqual(client.post("/api/clone/settings", json=settings).status_code, 200)
                stored = json.loads(manager.settings_path.read_text(encoding="utf-8"))
                self.assertEqual(stored["pipeline_version"], 2)
                self.assertEqual(client.get("/api/clone/config").json()["settings"]["reference_mode"], "source_video")
            finally:
                manager.executor.shutdown(wait=True)

    def test_settings_persist_and_tasks_capture_model(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = CloneManager(Mock(), lambda value: value, root=Path(temp))
            app = FastAPI()
            with patch("app.clone_center.CloneManager", return_value=manager):
                install_routes(app, Mock(), Mock())
            try:
                client = TestClient(app)
                settings = client.get("/api/clone/config").json()["settings"]
                self.assertEqual(settings["depth_model"], "small")
                settings["depth_model"] = "base"
                self.assertEqual(client.post("/api/clone/settings", json=settings).status_code, 200)
                self.assertEqual(client.get("/api/clone/config").json()["settings"]["depth_model"], "base")
                request = {"source_id": "a" * 32, "start": 0, "end": 2, "depth_mode": "portrait", "depth_model": "base"}
                with patch.object(manager, "asset", return_value={"duration": 2}), patch.object(manager.executor, "submit"):
                    task = manager.submit("depth", request)
                    request["depth_model"] = "small"
                    self.assertEqual(manager.get(task["id"])["request"]["depth_model"], "base")
                    request["depth_model"] = "invalid"
                    with self.assertRaisesRegex(ValueError, "模型"):
                        manager.submit("depth", request)
                settings["depth_model"] = "invalid"
                self.assertEqual(client.post("/api/clone/settings", json=settings).status_code, 400)
            finally:
                manager.executor.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()
