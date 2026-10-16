"""图片资源按需恢复，已有完整资源离线启动，失败不改动 H3。"""
import hashlib
import json
from unittest.mock import Mock, patch

import pytest

import app.qwen_dependencies as module
from app.comfy_client import ComfyClient
from app.h3_dependencies import load_manifest


@pytest.fixture
def local(tmp_path, monkeypatch):
    path = tmp_path / "scripts"
    path.mkdir()
    data = b"verified image weights"
    manifest = {"schema": 1, "version": "test-1", "models": {"diffusion_models/qwen.gguf": {
        "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
        "urls": ["https://modelscope.cn/models/example/test/resolve/master/qwen.gguf"],
    }}}
    (path / "qwen21-models.json").write_text(json.dumps(manifest))
    comfy = tmp_path / "vendor/ComfyUI"
    h3 = comfy / "models/diffusion_models/h3.safetensors"
    h3.parent.mkdir(parents=True)
    h3.write_bytes(b"existing H3")
    def download(urls, target, spec, emit):
        target.write_bytes(data)
    fetch = Mock(side_effect=download)
    monkeypatch.setattr(module, "download_verified", fetch)
    return tmp_path, comfy, data, fetch


def test_missing_and_corrupt_models_repaired_but_complete_second_start_is_offline(local):
    root, comfy, data, fetch = local
    assert module.prepare_qwen_models(root, comfy)
    assert not module.prepare_qwen_models(root, comfy)
    assert fetch.call_count == 1
    target = comfy / "models/diffusion_models/qwen.gguf"
    target.write_bytes(b"damaged")
    assert module.prepare_qwen_models(root, comfy)
    assert target.read_bytes() == data
    assert (comfy / "models/diffusion_models/h3.safetensors").read_bytes() == b"existing H3"


def test_image_download_failure_leaves_video_model_usable(local):
    root, comfy, _, fetch = local
    fetch.side_effect = OSError("network unavailable")
    with pytest.raises(OSError):
        module.prepare_qwen_models(root, comfy)
    assert (comfy / "models/diffusion_models/h3.safetensors").read_bytes() == b"existing H3"


def test_custom_runtime_is_not_modified(local):
    root, _, _, fetch = local
    assert not module.prepare_qwen_models(root, root / "another-project")
    fetch.assert_not_called()


def test_video_start_uses_stable_snapshot_until_image_compatibility_is_activated(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "h3-dependencies.json").write_text('{"version":"stable-h3"}')
    (scripts / "qwen21-dependencies.json").write_text('{"version":"qwen-feature"}')
    assert load_manifest(tmp_path)["version"] == "stable-h3"
    marker = tmp_path / "outputs/runtime/qwen-compat-active.json"
    marker.parent.mkdir(parents=True)
    marker.write_text('{"version":"qwen-feature"}')
    assert load_manifest(tmp_path)["version"] == "qwen-feature"


def test_failed_optional_compatibility_install_does_not_disable_prepared_h3(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "h3-dependencies.json").write_text('{"version":"stable-h3"}')
    client = ComfyClient()
    client._dependencies_prepared = True
    try:
        with patch("app.comfy_client.ROOT_DIR", tmp_path), \
                patch("app.comfy_client.COMFY_DIR", tmp_path / "vendor/ComfyUI"), \
                patch("app.h3_dependencies.prepare_h3_dependencies", side_effect=OSError("offline")), \
                pytest.raises(OSError):
            client.prepare_image_backend()
        assert client._dependencies_prepared
        assert load_manifest(tmp_path)["version"] == "stable-h3"
        assert not (tmp_path / "outputs/runtime/qwen-compat-active.json").exists()
    finally:
        client._startup_executor.shutdown()


def test_unsafe_model_path_is_rejected_before_download(local):
    root, comfy, _, fetch = local
    manifest = root / "scripts/qwen21-models.json"
    spec = json.loads(manifest.read_text())
    spec["models"]["../outside.gguf"] = next(iter(spec["models"].values()))
    manifest.write_text(json.dumps(spec))
    with pytest.raises(ValueError, match="非法路径"):
        module.prepare_qwen_models(root, comfy)
    fetch.assert_not_called()


@pytest.mark.parametrize("corrupt_final_hash", [False, True])
def test_split_model_is_atomically_assembled_and_whole_hash_verified(local, corrupt_final_hash):
    root, comfy, data, fetch = local
    path = root / "scripts/qwen21-models.json"
    manifest = json.loads(path.read_text())
    spec = manifest["models"]["diffusion_models/qwen.gguf"]
    pieces = [data[:8], data[8:]]
    spec["parts"] = [{"size": len(p), "sha256": hashlib.sha256(p).hexdigest(),
                      "urls": [f"https://modelscope.cn/models/example/test/resolve/master/{i}"]}
                     for i, p in enumerate(pieces)]
    if corrupt_final_hash:
        spec["sha256"] = "0" * 64
    path.write_text(json.dumps(manifest))
    target = comfy / "models/diffusion_models/qwen.gguf"
    target.write_bytes(b"preserve until replacement verified")
    def download(urls, target, spec, emit):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(pieces[int(urls[0].rsplit('/', 1)[-1])])
        return target
    fetch.side_effect = download
    if corrupt_final_hash:
        with pytest.raises(ValueError, match="合并校验失败"):
            module.prepare_qwen_models(root, comfy)
        assert target.read_bytes() == b"preserve until replacement verified"
    else:
        assert module.prepare_qwen_models(root, comfy)
        assert target.read_bytes() == data
        assert not module.prepare_qwen_models(root, comfy)
        assert not list((root / "outputs/runtime/qwen-model-parts").rglob("*.part"))
