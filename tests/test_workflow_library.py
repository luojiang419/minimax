import hashlib
import json
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.model_downloads import control, enqueue, worker
from app.workflow_library import WorkflowLibrary, fingerprint


def weight(path, key="tensor.weight"):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(
        {key: {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}
    ).encode()
    path.write_bytes(struct.pack("<Q", len(raw)) + raw + b"\0" * 4)
    return path


@pytest.fixture
def source():
    class Handler(BaseHTTPRequestHandler):
        body = b""
        ranges = []
        fail_first_at = None

        def do_GET(self):
            offset = int(
                self.headers.get("Range", "bytes=0-").split("=")[1].split("-")[0]
            )
            self.ranges.append(offset)
            self.send_response(206 if offset else 200)
            self.send_header("Content-Type", "application/octet-stream")
            if offset:
                self.send_header(
                    "Content-Range",
                    f"bytes {offset}-{len(self.body) - 1}/{len(self.body)}",
                )
            self.send_header("Content-Length", str(len(self.body) - offset))
            self.end_headers()
            if self.fail_first_at is not None and offset == 0:
                self.wfile.write(self.body[: self.fail_first_at])
                type(self).fail_first_at = None
            else:
                self.wfile.write(self.body[offset:])

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Handler, f"http://127.0.0.1:{server.server_port}/model"
    finally:
        server.shutdown()
        server.server_close()


def library_with_source(tmp_path, source):
    handler, url = source
    original = weight(tmp_path / "source.safetensors", "blocks.0.lora_A.weight")
    handler.body = original.read_bytes()
    catalog = {
        "version": "test",
        "models": {
            "test": {
                "id": "test",
                "name": "H3 测试 LoRA",
                "category": "LoRA",
                "family": "H3",
                "source": "魔搭",
                "download": {
                    "urls": [url],
                    "sha256": hashlib.sha256(handler.body).hexdigest(),
                    "size": len(handler.body),
                    "filename": "h3_test_lora.safetensors",
                    "relative_path": "loras/h3_test_lora.safetensors",
                },
            }
        },
        "workflows": [],
    }
    return WorkflowLibrary(tmp_path / "app", catalog=catalog)


def test_download_resumes_verifies_registers_and_only_removes_owned_file(
    tmp_path, source
):
    library = library_with_source(tmp_path, source)
    library.save_settings(str(tmp_path / "external-disk"))
    assert enqueue(library, ["test"], spawn=False)["started"] == ["test"]
    assert enqueue(library, ["test"], spawn=False)["started"] == []
    target = library.path("test", library.read())
    partial = target.with_name("." + target.name + ".workbench.part")
    source[0].fail_first_at = 17
    worker(library)
    assert partial.stat().st_size == 17
    assert library.read()["jobs"]["test"]["status"] == "failed"
    enqueue(library, ["test"], spawn=False)
    worker(library)
    assert source[0].ranges == [0, 17]
    assert target.read_bytes() == source[0].body
    assert not partial.exists()
    assert library.state()["models"][0]["state"] == "已下载"
    assert library.read()["models"]["test"]["owned"]
    assert enqueue(library, ["test"], spawn=False)["started"] == []
    library.remove(["test"])
    assert not target.exists()
    assert library.state()["models"][0]["state"] == "已移除"


def test_location_precedence_and_default_does_not_move_queued_jobs(tmp_path, source):
    library = library_with_source(tmp_path, source)
    enqueue(library, ["test"], spawn=False)
    assert library.path("test", library.read()).parent == library.comfy / "models/loras"
    control(library, ["test"], "cancel")
    library.save_settings(str(tmp_path / "disk-e"))
    enqueue(library, ["test"], {"test": str(tmp_path / "disk-f")}, spawn=False)
    library.save_settings(str(tmp_path / "disk-d"))
    assert library.path("test", library.read()).parent == tmp_path / "disk-f"
    worker(library)
    assert library.path("test", library.read()).is_file()


def test_wrong_checksum_never_installs_and_does_not_overwrite_existing(
    tmp_path, source
):
    library = library_with_source(tmp_path, source)
    library.catalog["models"]["test"]["download"]["sha256"] = "0" * 64
    enqueue(library, ["test"], spawn=False)
    worker(library)
    target = library.path("test", library.read())
    assert not target.exists()
    assert library.read()["jobs"]["test"]["status"] == "failed"
    target.write_bytes(b"user-data")
    enqueue(library, ["test"], spawn=False)
    worker(library)
    assert target.read_bytes() == b"user-data"
    assert library.read()["jobs"]["test"]["status"] == "failed"


def test_valid_existing_file_is_referenced_and_cannot_be_deleted_as_download(
    tmp_path, source
):
    library = library_with_source(tmp_path, source)
    target = library.path("test", library.read())
    target.parent.mkdir(parents=True)
    target.write_bytes(source[0].body)
    before = fingerprint(target)
    assert library.state()["models"][0]["state"] == "已引用"
    library.remove(["test"])
    assert target.is_file() and fingerprint(target) == before
    identifier = library.register(str(target), "H3", "LoRA")
    assert identifier == "test"
    assert library.state()["models"][0]["state"] == "已引用"


def make_workflow(library, tmp_path):
    identifiers = {}
    for key, name, category in [
        ("main", "krea2_turbo.safetensors", "图片主模型"),
        ("encoder", "qwen3vl_4b.safetensors", "文本编码器"),
        ("vae", "qwen_image_vae.safetensors", "VAE"),
    ]:
        path = weight(tmp_path / ("other-" + key) / name)
        identifiers[key] = library.register(str(path), "Krea2", category)
    return {
        **identifiers,
        "name": "跨磁盘组合",
        "family": "Krea2",
        "type": "图片",
        "steps": 8,
        "cfg": 1,
        "loras": [],
    }


def test_workflow_persistence_default_snapshot_and_leases_protect_paths(tmp_path):
    library = WorkflowLibrary(
        tmp_path / "root", catalog={"version": "test", "models": {}, "workflows": []}
    )
    workflow = make_workflow(library, tmp_path)
    identifier = library.save_workflow(workflow)
    library.set_default("图片", identifier)
    snapshot = library.snapshot("图片", lease="image-job")
    assert snapshot["id"] == identifier
    assert (
        len(
            {
                str(__import__("pathlib").Path(m["path"]).parent)
                for m in snapshot["models"]
            }
        )
        == 3
    )
    assert library.read()["defaults"]["图片"] == identifier
    with pytest.raises(ValueError, match="正在被"):
        library.remove([workflow["main"]])
    library.release("image-job")
    library.remove([workflow["main"]])
    assert all(
        __import__("pathlib").Path(m["path"]).is_file() for m in snapshot["models"]
    )
    assert not library.state()["workflows"][0]["usable"]
    # Snapshot is independent of subsequent workflow edits.
    changed = {**workflow, "steps": 12}
    library.save_workflow(changed, identifier)
    assert snapshot["steps"] == 8


def test_cross_family_and_invalid_strength_are_rejected(tmp_path):
    library = WorkflowLibrary(
        tmp_path / "root", catalog={"version": "test", "models": {}, "workflows": []}
    )
    workflow = make_workflow(library, tmp_path)
    wrong = weight(tmp_path / "qwen_image_2.1_vae_bf16.safetensors")
    with pytest.raises(ValueError, match="不兼容"):
        library.register(str(wrong), "Krea2", "VAE")
    workflow["cfg"] = float("nan")
    with pytest.raises(ValueError, match="参数无效"):
        library.save_workflow(workflow)


def test_pause_and_cancel_do_not_start_network_or_delete_partial(tmp_path, source):
    library = library_with_source(tmp_path, source)
    enqueue(library, ["test"], spawn=False)
    control(library, ["test"], "pause")
    worker(library)
    assert source[0].ranges == []
    assert library.read()["jobs"]["test"]["status"] == "paused"
    control(library, ["test"], "cancel")
    worker(library)
    assert source[0].ranges == []


def test_modified_managed_file_is_preserved_on_remove(tmp_path, source):
    library = library_with_source(tmp_path, source)
    enqueue(library, ["test"], spawn=False)
    worker(library)
    target = library.path("test", library.read())
    target.write_bytes(b"new-user-data")
    with pytest.raises(ValueError, match="替换或修改"):
        library.remove(["test"])
    assert target.read_bytes() == b"new-user-data"
