from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from app.upscale_task import upscale_saved_video


@pytest.fixture(autouse=True)
def offline_backend():
    with patch("app.comfy_client.ComfyClient.probe", return_value={"ready": False, "state": "offline"}):
        yield


def test_upscale_keeps_original_and_uses_distinct_suffix(tmp_path: Path):
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    original = folder / "cloud-h3-abc.mp4"
    original.write_bytes(b"original")

    def render(task):
        Path(task["output"]).write_bytes(b"upscaled")

    with patch("app.upscale_task.prepare_auxiliary"), patch("app.clone_worker.upscale", side_effect=render) as worker:
        result = upscale_saved_video(original.name, root=tmp_path)
        assert upscale_saved_video(original.name, root=tmp_path) == result

    assert worker.call_count == 1
    assert original.read_bytes() == b"original"
    assert result.name == "cloud-h3-abc-2x.mp4"
    assert result.read_bytes() == b"upscaled"
    assert not (folder / "cloud-h3-abc-2x.partial.mp4").exists()


def test_upscale_rejects_outside_paths_and_processed_video(tmp_path: Path):
    with pytest.raises(ValueError):
        upscale_saved_video("../other.mp4", root=tmp_path)
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    (folder / "clip-2x.mp4").write_bytes(b"processed")
    with pytest.raises(ValueError):
        upscale_saved_video("clip-2x.mp4", root=tmp_path)


@pytest.mark.parametrize("engine", ["realesrgan", "vosr2", "topaz", "dlss"])
def test_saved_upscale_holds_generation_lock_through_cleanup_and_render(tmp_path, engine):
    from app.process_lock import InterProcessLock

    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    (folder / "node-downloaded.mp4").write_bytes(b"original")
    calls = []

    def assert_locked():
        with pytest.raises(TimeoutError), InterProcessLock(tmp_path / "outputs/runtime/clone-gpu.lock", 0):
            pytest.fail("交接和推理期间必须持有生成锁")

    def release(*_args):
        assert_locked()
        calls.append("release-confirmed")

    def render(*args, **_kwargs):
        assert_locked()
        assert calls == ["release-confirmed"]
        target = Path(args[0]["output"]) if engine == "realesrgan" else args[1]
        target.write_bytes(b"upscaled")

    worker = {"realesrgan": "app.clone_worker.upscale", "vosr2": "app.vosr_upscale.run_vosr_upscale",
              "topaz": "app.topaz_upscale.run_topaz_upscale", "dlss": "app.dlss_upscale.run_dlss_upscale"}[engine]
    with (
        patch("app.upscale_task.release_local_models_for_auxiliary", side_effect=release),
        patch("app.upscale_task.prepare_auxiliary"),
        patch("app.dlss5_runtime.prepare_runtime"),
        patch(worker, side_effect=render),
    ):
        result = upscale_saved_video("node-downloaded.mp4", root=tmp_path,
                                     settings={"engine": engine, "topaz_model": "prob-4"})
    assert result.read_bytes() == b"upscaled"
    if engine == "dlss":
        assert result.name == "node-downloaded-dlss5-2x.mp4"
    with InterProcessLock(tmp_path / "outputs/runtime/clone-gpu.lock", 0):
        pass


def test_clone_dlss_uses_shared_backend(tmp_path):
    from app.clone_worker import upscale

    source, target = tmp_path / "original.mp4", tmp_path / "output-dlss5-1.67x.mp4"
    with (patch("app.dlss5_runtime.prepare_runtime") as preparation,
          patch("app.dlss_upscale.run_dlss_upscale", return_value={"engine": "dlss"}) as backend):
        assert upscale({"source": str(source), "output": str(target),
                        "upscale_settings": {"engine": "dlss", "dlss_scale": 1.67}}) == {"engine": "dlss"}
    assert backend.call_args.args == (source, target)
    assert backend.call_args.kwargs["scale"] == 1.67
    preparation.assert_called_once()


def test_saved_dlss_archives_each_scale_separately(tmp_path):
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    source = folder / "clip.mp4"
    source.write_bytes(b"original")
    legacy = folder / "clip-dlss-2x.mp4"
    legacy.write_bytes(b"previous DLSS release")

    def render(source, target, *, scale, **kwargs):
        target.write_text(str(scale))

    with (patch("app.dlss5_runtime.prepare_runtime") as preparation,
          patch("app.dlss_upscale.run_dlss_upscale", side_effect=render) as worker):
        for scale in (2, 1.67, 4, 1.67):
            result = upscale_saved_video(source.name, root=tmp_path, settings={"engine": "dlss", "dlss_scale": scale})
            assert result.name == f"clip-dlss5-{scale:g}x.mp4"
            assert result.read_text() == str(scale)
        with pytest.raises(ValueError, match="不能重复超分"):
            upscale_saved_video(result.name, root=tmp_path)
    assert worker.call_count == 3
    assert preparation.call_count == 3
    assert legacy.read_bytes() == b"previous DLSS release"


def test_saved_upscale_stops_before_worker_if_cleanup_fails(tmp_path):
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    source = folder / "clip.mp4"
    source.write_bytes(b"original")
    with (
        patch("app.upscale_task.release_local_models_for_auxiliary", side_effect=RuntimeError("清理失败")),
        patch("app.clone_worker.upscale") as worker,
        pytest.raises(RuntimeError, match="清理失败"),
    ):
        upscale_saved_video(source.name, root=tmp_path)
    worker.assert_not_called()
    assert list(folder.iterdir()) == [source]


def test_concurrent_saved_upscale_waits_for_first_job_and_reuses_result(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    source = folder / "clip.mp4"
    source.write_bytes(b"original")
    rendering, complete, second_started = Event(), Event(), Event()

    def render(task):
        target = Path(task["output"])
        target.write_bytes(b"partial")
        rendering.set()
        assert complete.wait(5)
        assert target.read_bytes() == b"partial"
        target.write_bytes(b"complete")

    def second():
        second_started.set()
        return upscale_saved_video(source.name, root=tmp_path)

    with (
        patch("app.upscale_task.prepare_auxiliary"),
        patch("app.clone_worker.upscale", side_effect=render) as worker,
        patch("app.upscale_task.release_local_models_for_auxiliary") as cleanup,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        first = executor.submit(upscale_saved_video, source.name, root=tmp_path)
        try:
            assert rendering.wait(5)
            other = executor.submit(second)
            assert second_started.wait(5)
        finally:
            complete.set()
        assert first.result(timeout=5) == other.result(timeout=5)
    assert worker.call_count == cleanup.call_count == 1
    assert source.read_bytes() == b"original"
    assert first.result().read_bytes() == b"complete"


def test_clone_auxiliary_stops_before_worker_on_failed_cleanup(tmp_path):
    from app.clone_center import CloneManager

    manager = Mock()
    manager.canceled.return_value = False
    callback = Mock()
    with (
        patch("app.clone_center.GPU_LOCK", tmp_path / "clone-gpu.lock"),
        patch("app.gpu_scheduler.release_local_models_for_auxiliary", side_effect=RuntimeError("清理失败")),
        pytest.raises(RuntimeError, match="清理失败"),
    ):
        CloneManager.gpu_work(manager, "test", callback)
    callback.assert_not_called()


def test_cuda_preflight_oom_explains_local_gpu_and_preserves_raw_error():
    from app.clone_worker import upscale

    with (
        patch("torch.cuda.is_available", return_value=True),
        patch("torch.ones", side_effect=RuntimeError("CUDA out of memory. Tried to allocate 2 GiB")),
        pytest.raises(RuntimeError, match="本地显卡空闲显存不足") as failure,
    ):
        upscale({"upscale_settings": {"engine": "realesrgan"}})
    assert "CUDA out of memory. Tried to allocate 2 GiB" in str(failure.value)
