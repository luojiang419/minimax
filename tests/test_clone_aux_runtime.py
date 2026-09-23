from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.clone_aux_runtime import prepare_auxiliary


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
            },
            "llama_archives": {"llama.zip": spec("llama.zip"), "cudart.zip": spec("cudart.zip")},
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
        with patch("app.clone_depth_runtime.urllib.request.urlopen", side_effect=self._response) as fetch:
            prepare_auxiliary(self.root, qwen=True, upscale=True, emit=lambda percent, message: progress.append(message))
            self.assertEqual(fetch.call_count, 5)
            self.assertEqual((self.root / "vendor/clone-llama/ready.json").read_text(), '{"release": "test"}')
            self.assertTrue((self.root / "models/clone/upscale/RealESRGAN_x2plus.pth").is_file())
            self.assertTrue(any("已就绪" in item for item in progress))
            prepare_auxiliary(self.root, qwen=True, upscale=True)
            self.assertEqual(fetch.call_count, 5)
            (self.root / "models/clone/upscale/RealESRGAN_x2plus.pth").write_bytes(b"broken")
            prepare_auxiliary(self.root, upscale=True)
            self.assertEqual(fetch.call_count, 6)

    def test_cancel_before_download_preserves_task_state(self):
        with self.assertRaises(InterruptedError):
            prepare_auxiliary(self.root, qwen=True, canceled=lambda: True)
        self.assertFalse((self.root / "models/clone/qwen/mmproj.gguf").exists())


if __name__ == "__main__":
    unittest.main()
