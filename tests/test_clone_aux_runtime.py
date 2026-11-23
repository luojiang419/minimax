from __future__ import annotations

import hashlib
import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.clone_aux_runtime import cleanup_llama_archives, prepare_auxiliary


def archive(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as bundle:
        for name, data in files.items():
            bundle.writestr(name, data)
    return stream.getvalue()


class CloneAuxRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "scripts").mkdir()
        self.blobs = {
            "mmproj.gguf": b"projector",
            "Qwen3-VL-4B-Q4_K_M.gguf": b"qwen weights",
            "RealESRGAN_x2plus.pth": b"upscale weights",
            "sam2.1_hiera_tiny.pt": b"tracking weights",
            "sam2-source.zip": archive({
                "sam2-test/sam2/__init__.py": b"",
                "sam2-test/sam2/build_sam.py": b"def build_sam2_video_predictor(): pass",
                "sam2-test/sam2/configs/sam2.1/sam2.1_hiera_t.yaml": b"model: {}",
            }),
            "minimax_h3_ref2va_pruned_int8_convrot.safetensors": b"reference weights",
            "llama.zip": archive({"llama-server.exe": b"server", "llama-server-impl.dll": b"impl", "ggml-cuda.dll": b"cuda"}),
            "cudart.zip": archive({"cudart64_12.dll": b"runtime"}),
        }

        def spec(name):
            data = self.blobs[name]
            return {"urls": [f"https://example.invalid/{name}"], "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

        manifest = {
            "llama_release": "test",
            "models": {
                "qwen/mmproj.gguf": spec("mmproj.gguf"),
                "qwen/Qwen3-VL-4B-Q4_K_M.gguf": spec("Qwen3-VL-4B-Q4_K_M.gguf"),
                "upscale/RealESRGAN_x2plus.pth": spec("RealESRGAN_x2plus.pth"),
                "tracking/sam2.1_hiera_tiny.pt": spec("sam2.1_hiera_tiny.pt"),
            },
            "llama_archives": {"llama.zip": spec("llama.zip"), "cudart.zip": spec("cudart.zip")},
            "reference_model": spec("minimax_h3_ref2va_pruned_int8_convrot.safetensors"),
            "tracking_python_source": {
                **spec("sam2-source.zip"), "version": "test-minimal1", "root": "sam2-test",
            },
        }
        (self.root / "scripts/clone-models.json").write_text(json.dumps(manifest), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def _response(self, request, timeout):
        name = request.full_url.rsplit("/", 1)[-1]
        response = io.BytesIO(self.blobs[name])
        response.status = 200
        response.headers = {}
        return response

    def test_missing_resources_install_and_existing_resources_are_reused(self):
        progress = []
        old_cache = self.root / "vendor/clone-downloads/ref2va"
        old_cache.mkdir(parents=True)
        (old_cache / "000.part").write_bytes(b"old chunk")
        with patch("app.clone_depth_runtime.urllib.request.urlopen", side_effect=self._response) as fetch:
            prepare_auxiliary(self.root, qwen=True, upscale=True, reference=True, emit=lambda percent, message: progress.append(message))
            self.assertEqual(fetch.call_count, 6)
            self.assertEqual((self.root / "vendor/clone-llama/ready.json").read_text(), '{"release": "test"}')
            self.assertTrue((self.root / "models/clone/upscale/RealESRGAN_x2plus.pth").is_file())
            self.assertTrue((self.root / "vendor/ComfyUI/models/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors").is_file())
            self.assertFalse(old_cache.exists())
            self.assertTrue((self.root / "vendor/clone-downloads/llama.zip").is_file())
            self.assertTrue(any("已就绪" in item for item in progress))
            cleanup_llama_archives(self.root)
            self.assertFalse((self.root / "vendor/clone-downloads/llama.zip").exists())
            self.assertFalse((self.root / "vendor/clone-downloads/cudart.zip").exists())
            prepare_auxiliary(self.root, qwen=True, upscale=True, reference=True)
            self.assertEqual(fetch.call_count, 6)
            (self.root / "models/clone/upscale/RealESRGAN_x2plus.pth").write_bytes(b"broken")
            prepare_auxiliary(self.root, upscale=True)
            self.assertEqual(fetch.call_count, 7)

    def test_cancel_before_download_preserves_task_state(self):
        with self.assertRaises(InterruptedError):
            prepare_auxiliary(self.root, qwen=True, canceled=lambda: True)
        self.assertFalse((self.root / "models/clone/qwen/mmproj.gguf").exists())

    def test_reference_model_uses_configured_comfy_directory(self):
        comfy_dir = self.root / "another-comfy"
        with patch("app.clone_depth_runtime.urllib.request.urlopen", side_effect=self._response):
            prepare_auxiliary(self.root, reference=True, comfy_dir=comfy_dir)
        self.assertTrue((comfy_dir / "models/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors").is_file())
        self.assertFalse((self.root / "vendor/ComfyUI/models/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors").exists())

    def test_tracking_installs_verified_model_and_managed_official_source(self):
        completed = subprocess.CompletedProcess([], 0, "", "")
        progress = []
        with patch("app.clone_depth_runtime.urllib.request.urlopen", side_effect=self._response), \
             patch("app.clone_aux_runtime.subprocess.run", return_value=completed):
            runtime = prepare_auxiliary(self.root, tracking=True, emit=lambda percent, _message: progress.append(percent))
        source = Path(runtime["tracking_python"])
        self.assertTrue((self.root / "models/clone/tracking/sam2.1_hiera_tiny.pt").is_file())
        self.assertTrue((source / "sam2/build_sam.py").is_file())
        ready = json.loads((source.parent / "ready.json").read_text(encoding="utf-8"))
        self.assertEqual(ready["version"], "test-minimal1")
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], 100)


if __name__ == "__main__":
    unittest.main()
