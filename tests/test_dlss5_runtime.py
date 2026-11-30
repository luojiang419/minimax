"""首次使用、已安装复用和损坏修复使用同一份完整下载清单。"""

import hashlib
import json
import shutil
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from app import dlss5_runtime as runtime


@pytest.fixture
def fake_bundle(tmp_path):
    archive = tmp_path / "upstream.zip"
    files = {}
    with ZipFile(archive, "w") as release:
        for name in runtime.REQUIRED_RUNTIME_FILES + runtime.MEDIA_FILES:
            data = name.encode()
            release.writestr(runtime._archive_member(name), data)
            files[name] = dict(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    manifest = {"schema": 1, "version": runtime.RUNTIME.name, "distribution": "modelscope", "files": files,
                "archive": {"filename": archive.name, "size": archive.stat().st_size,
                            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                            "urls": ["https://modelscope.cn/models/test/repo/resolve/master/upstream.zip"]}}
    path = tmp_path / runtime.MANIFEST
    path.parent.mkdir()
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return archive


def test_missing_runtime_and_tools_download_then_reuse_and_repair(tmp_path, fake_bundle):
    def download(_urls, target, *_):
        shutil.copyfile(fake_bundle, target)
        return target

    with (patch.object(runtime, "find_tool", return_value=None),
          patch.object(runtime, "download_verified", side_effect=download) as fetch):
        target = runtime.install_runtime(tmp_path)
        for name in runtime.REQUIRED_RUNTIME_FILES + runtime.MEDIA_FILES:
            assert (target / name).read_bytes() == name.encode()
        assert all(runtime.find_media_tools(tmp_path))
        assert runtime.install_runtime(tmp_path) == target
        fetch.assert_called_once()
        (target / "nvngx_dlssnr.dll").write_bytes(b"x" * len(b"nvngx_dlssnr.dll"))
        assert runtime.install_runtime(tmp_path) == target
        assert (target / "nvngx_dlssnr.dll").read_bytes() == b"nvngx_dlssnr.dll"
        assert fetch.call_count == 2
        assert not (target / fake_bundle.name).exists()


def test_manual_import_rejects_wrong_archive_and_reuses_workbench_media(tmp_path, fake_bundle):
    bad_archive = tmp_path / "bad.zip"
    bad_archive.write_bytes(b"broken")
    with patch.object(runtime, "find_tool", return_value="existing-tool"):
        with pytest.raises(ValueError, match="SHA-256"):
            runtime.install_runtime(tmp_path, bad_archive)
        target = runtime.install_runtime(tmp_path, fake_bundle)
        assert all((target / name).is_file() for name in runtime.REQUIRED_RUNTIME_FILES)
        assert not any((target / name).exists() for name in runtime.MEDIA_FILES)
