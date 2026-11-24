"""批量操作覆盖完整分页、跳过/强制模式、单项失败及安全打包。"""
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.library import paginate_video_files
from app.works_batch import install_routes


def client_for(folder, start, status):
    class Jobs:
        def page_works(self, **kwargs):
            if kwargs.get("query"):
                kwargs["allowed_outputs"] = set()
            return paginate_video_files(folder, [], **kwargs)
    app = FastAPI()
    install_routes(app, Jobs(), folder, start, status)
    return TestClient(app)


def test_all_pages_skip_any_engine_and_continue_after_failure(tmp_path):
    for i in range(235):
        (tmp_path / f"clip-{i:03d}.mp4").write_bytes(b"original")
    for name in ["clip-000-2x.mp4", "clip-001-vosr2-2x.mp4", "clip-002-topaz-prob-4-2x.mp4",
                 "clip-004-dlss-1.67x.mp4", "clip-005-dlss5-1.67x.mp4"]:
        (tmp_path / name).write_bytes(b"upscaled")
    calls = []

    def start(payload):
        calls.append(payload)
        if payload["filename"] == "clip-003.mp4":
            raise HTTPException(500, "fixture failure")
        return {"task_id": payload["filename"], "status": "running"}

    client = client_for(tmp_path, start, lambda task: {"status": "done", "output": f"/outputs/{task}"})
    response = client.post("/api/upscale-batches", json={"mode": "skip"})
    assert response.status_code == 200
    data = response.json()
    assert (data["total"], data["skipped"], data["failed"], data["done"]) == (235, 5, 1, 229)
    assert len(calls) == 230 and not any(call["force"] for call in calls)
    assert client.get(f'/api/upscale-batches/{data["batch_id"]}').json()["done"] == 229
    calls.clear()
    result = client.post("/api/upscale-batches", json={"filenames": ["clip-000.mp4", "clip-000.mp4"], "mode": "all"}).json()
    assert result["total"] == 1 and calls == [{"filename": "clip-000.mp4", "force": True}]


def test_variant_filter_and_zip_only_include_matching_completed_videos(tmp_path):
    for name in ["clip.mp4", "clip-2x.mp4", "clip-vosr2-2x.mp4", "other-topaz-prob-4-2x.mp4", "clip-2x.partial.mp4"]:
        (tmp_path / name).write_bytes(name.encode())
    client = client_for(tmp_path, lambda _: None, lambda _: None)
    result = paginate_video_files(tmp_path, [], upscaled_only=True, limit=2)
    assert result["total"] == 3 and len(result["items"]) == 2
    originals = paginate_video_files(tmp_path, [], limit=200)["items"]
    assert next(item for item in originals if item["filename"] == "clip.mp4")["has_upscaled"]
    response = client.post("/api/works/download-batch", json={"media_type": "upscaled", "query": "clip"})
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {"clip-2x.mp4", "clip-vosr2-2x.mp4"}
        assert archive.read("clip-2x.mp4") == b"clip-2x.mp4"
    ticket = client.post("/api/works/download-batches", json={"media_type":"upscaled"}).json()
    assert ticket["total"] == 3
    assert client.get(ticket["url"]).status_code == 200
    assert client.get(ticket["url"]).status_code == 404
    assert client.post("/api/works/download-batch", json={"filenames": ["../clip.mp4"]}).status_code == 400
    assert client.post("/api/upscale-batches", json={"filenames": ["missing.mp4"]}).status_code == 404
    assert client.post("/api/upscale-batches", json={"mode": "invalid"}).status_code == 400


def test_force_failure_keeps_previous_result_and_original(tmp_path):
    from app.upscale_task import upscale_saved_video
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    (folder / "clip.mp4").write_bytes(b"original")
    target = folder / "clip-2x.mp4"
    target.write_bytes(b"existing")

    class Comfy:
        def __init__(self):
            from unittest.mock import Mock
            self._startup_executor = Mock()

    with patch("app.upscale_task.release_local_models_for_auxiliary"), patch("app.comfy_client.ComfyClient", Comfy):
        with patch("app.upscale_task._upscale_locked", side_effect=RuntimeError("render failed")):
            import pytest
            with pytest.raises(RuntimeError, match="render failed"):
                upscale_saved_video("clip.mp4", root=tmp_path, settings={"engine": "realesrgan"}, force=True)
        assert target.read_bytes() == b"existing"
        assert (folder / "clip.mp4").read_bytes() == b"original"
