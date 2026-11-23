"""VOSR 配套完整性、按需修复、引擎分流和流式音视频合同。"""

import hashlib
import json
import shutil
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest

from app import vosr_runtime
from app.upscale_settings import (
    DEFAULTS,
    load_upscale_settings,
    save_upscale_settings,
    upscale_output_suffix,
)
from app.upscale_task import upscale_saved_video

ROOT = Path(__file__).resolve().parents[1]


def test_complete_model_manifest_rejects_partial_or_unverified_assets(tmp_path):
    path = tmp_path / "scripts/vosr2-models.json"
    path.parent.mkdir()
    manifest = vosr_runtime.load_manifest(ROOT)
    assert len(manifest["models"]) == 5
    assert sum(spec["size"] for spec in manifest["models"].values()) == 6972392281
    assert manifest["base_runtime"] == "scripts/clone-depth-runtime.json"
    path.write_text(json.dumps(manifest))
    assert vosr_runtime.load_manifest(tmp_path) == manifest
    manifest["models"].pop("dinov2_vitl14_pretrain.pth")
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="完整配套"):
        vosr_runtime.load_manifest(tmp_path)


def test_real_http_download_reuses_models_and_repairs_corruption(tmp_path):
    requests = []

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            requests.append(self.path)
            body = ("verified-" + self.path).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    specs = {}
    for name in vosr_runtime.MODEL_FILES:
        body = ("verified-/" + name).encode()
        specs[name] = {
            "size": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "urls": [f"http://127.0.0.1:{server.server_port}/{name}"],
        }
    try:
        with patch.object(
            vosr_runtime, "load_manifest", return_value={"models": specs}
        ):
            target = vosr_runtime.prepare_models(tmp_path)
            assert len(requests) == 5
            vosr_runtime.prepare_models(tmp_path)
            assert len(requests) == 5
            (target / "args.json").write_bytes(b"broken")
            vosr_runtime.prepare_models(tmp_path)
            assert len(requests) == 6 and requests[-1] == "/args.json"
            assert (target / "args.json").read_bytes() == b"verified-/args.json"
            with pytest.raises(InterruptedError):
                vosr_runtime.prepare_models(tmp_path, canceled=lambda: True)
    finally:
        server.shutdown()
        server.server_close()


@patch("app.comfy_client.ComfyClient.probe", return_value={"ready": False, "state": "offline"})
def test_vosr_settings_and_history_do_not_download_realesrgan(_probe, tmp_path):
    settings = {**DEFAULTS, "engine": "vosr2"}
    save_upscale_settings(settings, tmp_path)
    assert load_upscale_settings(tmp_path) == settings
    assert upscale_output_suffix(settings) == "-vosr2-2x"
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    source = folder / "clip.mp4"
    source.write_bytes(b"original")

    def render(_source, target, *_args, **_kwargs):
        target.write_bytes(b"vosr2")

    with (
        patch("app.vosr_upscale.run_vosr_upscale", side_effect=render) as run,
        patch("app.upscale_task.prepare_auxiliary") as prepare,
    ):
        result = upscale_saved_video("clip.mp4", root=tmp_path)
        assert result.name == "clip-vosr2-2x.mp4"
        assert upscale_saved_video("clip.mp4", root=tmp_path) == result
        assert run.call_count == 1
        prepare.assert_not_called()
    assert source.read_bytes() == b"original"


def test_missing_python_dependencies_reuse_modelscope_runtime(tmp_path):
    from types import SimpleNamespace

    folder = tmp_path / "scripts"
    folder.mkdir()
    shutil.copyfile(
        ROOT / "scripts/clone-depth-runtime.json", folder / "clone-depth-runtime.json"
    )
    results = [
        SimpleNamespace(returncode=1, stderr="missing torch"),
        SimpleNamespace(returncode=0, stderr=""),
    ]
    with (
        patch("app.vosr_runtime.subprocess.run", side_effect=results),
        patch("app.clone_depth_runtime.select_variant", return_value={"id": "cuda"}),
        patch(
            "app.clone_depth_runtime.install_runtime", return_value=tmp_path / "base"
        ) as install,
        patch(
            "app.image_background_runtime.prepare_dependencies",
            return_value=tmp_path / "extra",
        ) as extra,
    ):
        command = vosr_runtime.worker_command(tmp_path)
    assert command[1:3] == ["-I", "-S"]
    assert str(tmp_path / "extra") in command
    assert str(tmp_path / "base/runtime/video-depth-worker/_internal") in command
    install.assert_called_once()
    extra.assert_called_once()


def test_upgrade_stage_rejects_missing_vosr_source_or_manifest(tmp_path):
    from scripts.installer.check_h3_release import BOOTSTRAP_FILES, validate_source

    for name in BOOTSTRAP_FILES:
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, destination)
    assert "app/vosr_runtime.py" in validate_source(ROOT, tmp_path)["bootstrap_sha256"]
    (tmp_path / "scripts/vosr2-models.json").unlink()
    with pytest.raises(ValueError, match="vosr2-models.json"):
        validate_source(ROOT, tmp_path)


def test_clone_worker_vosr_branch_uses_common_adapter(tmp_path):
    from app.clone_worker import upscale

    task = {
        "source": str(tmp_path / "source.mp4"),
        "output": str(tmp_path / "out.mp4"),
        "upscale_settings": {**DEFAULTS, "engine": "vosr2"},
    }
    with patch(
        "app.vosr_upscale.run_vosr_upscale", return_value={"engine": "vosr2"}
    ) as run:
        assert upscale(task) == {"engine": "vosr2"}
    assert run.call_args.args[:2] == (Path(task["source"]), Path(task["output"]))


@patch("app.comfy_client.ComfyClient.probe", return_value={"ready": False, "state": "offline"})
def test_vosr_failed_history_preserves_original_and_no_partial(_probe, tmp_path):
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    source = folder / "clip.mp4"
    source.write_bytes(b"original")

    def fail(_source, target, *_args, **_kwargs):
        target.write_bytes(b"partial")
        raise RuntimeError("inference failed")

    with (
        patch("app.vosr_upscale.run_vosr_upscale", side_effect=fail),
        pytest.raises(RuntimeError),
    ):
        upscale_saved_video(
            "clip.mp4", root=tmp_path, settings={**DEFAULTS, "engine": "vosr2"}
        )
    assert list(folder.iterdir()) == [source]
    assert source.read_bytes() == b"original"


@pytest.mark.parametrize("fails", [False, True])
def test_isolated_worker_protocol_is_utf8_and_archives_only_success(tmp_path, fails):
    from app.vosr_upscale import run_vosr_upscale

    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json,sys\nfrom pathlib import Path\n"
        "task=json.loads(Path(sys.argv[-1]).read_text(encoding='utf-8'))\n"
        "Path(task['output']).write_bytes(b'completed')\n"
        "print(json.dumps({'percent':50,'message':'正在超分'},ensure_ascii=False),flush=True)\n"
        f"sys.exit(3) if {fails!r} else None\n"
        "print(json.dumps({'result':{'engine':'vosr2'}}),flush=True)\n",
        encoding="utf-8",
    )
    source, target = tmp_path / "source.mp4", tmp_path / "target.mp4"
    source.write_bytes(b"original")
    target.write_bytes(b"old target")
    messages = []
    with (
        patch(
            "app.vosr_upscale.worker_command",
            return_value=[sys.executable, str(worker)],
        ),
        patch("app.vosr_upscale.find_tool", return_value="ffmpeg"),
        patch("app.vosr_upscale.prepare_models", return_value=tmp_path),
    ):
        if fails:
            with pytest.raises(RuntimeError, match="超分失败"):
                run_vosr_upscale(
                    source,
                    target,
                    {},
                    root=tmp_path,
                    emit=lambda _, message: messages.append(message),
                )
            assert target.read_bytes() == b"old target"
        else:
            assert run_vosr_upscale(
                source,
                target,
                {},
                root=tmp_path,
                emit=lambda _, message: messages.append(message),
            ) == {"engine": "vosr2"}
            assert target.read_bytes() == b"completed"
    assert messages == ["正在超分"]
    assert source.read_bytes() == b"original"
    assert not list((tmp_path / ".vosr2-tmp").iterdir())


@pytest.mark.parametrize("oom_failures", [0, 2, 5])
def test_streaming_video_preserves_frames_fps_audio_with_test_inference(tmp_path, oom_failures):
    """真实 FFmpeg 管线，替换昂贵神经网络；真实权重推理另行记录。"""
    import subprocess

    from app.vosr_worker import probe_video, run

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg unavailable")
    source, target = tmp_path / "source.mp4", tmp_path / "out.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x48:rate=30000/1001",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "0.1001",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
    )
    digest = hashlib.sha256(source.read_bytes()).hexdigest()

    from types import SimpleNamespace
    from unittest.mock import Mock

    model = SimpleNamespace(vae_tile_batch_size=4, use_low_memory=Mock())
    calls = []

    def render(_model, image, **kwargs):
        calls.append({"image": image.clone(), **kwargs})
        if len(calls) <= oom_failures:
            raise __import__('torch').cuda.OutOfMemoryError('test allocation')
        return image.repeat_interleave(2, 1).repeat_interleave(2, 2)

    task = {
        "source": str(source),
        "output": str(target),
        "bundle": str(tmp_path),
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
    }
    with (
        patch("third_party.vosr2.loader.load_vosr2", return_value=model),
        patch("third_party.vosr2.inference.run_vosr2", side_effect=render),
        # 显式从实验大批量开始，独立覆盖缩批和最终卸载；不依赖自动默认值。
        patch("app.vosr_worker.select_runtime_profile", return_value={
            "mode": "resident", "keep_models_loaded": True,
            "tile_batch_size": 24, "vae_tile_batch_size": 4, "gpu_pipeline": True,
        }),
        patch("torch.cuda.is_bf16_supported", return_value=False),
        patch("torch.cuda.is_available", return_value=bool(oom_failures)),
        patch("torch.cuda.mem_get_info", return_value=(40*1024**3, 48*1024**3)),
        patch("torch.cuda.empty_cache"),
        patch("torch.cuda.reset_peak_memory_stats"),
        patch("torch.cuda.max_memory_allocated", return_value=0),
        patch("torch.cuda.max_memory_reserved", return_value=0),
    ):
        result = run(task, lambda *_: None)
    info = probe_video(ffprobe, target)
    assert (
        info["width"],
        info["height"],
        info["frames"],
        info["fps"],
        info["audio"],
    ) == (128, 96, 3, "30000/1001", True)
    assert result["frames"] == 3
    assert len(calls) == 3 + oom_failures
    if oom_failures:
        import torch
        for call in calls[1:oom_failures+1]:
            torch.testing.assert_close(calls[0]['image'], call['image'])
        assert len(result['memory_fallbacks']) == oom_failures
        assert all(event['frame'] == 1 for event in result['memory_fallbacks'])
    if oom_failures == 5:
        model.use_low_memory.assert_called_once()
        assert result['runtime_profile']['mode'] == 'low_memory_fallback'
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(target), "-f", "null", "-"], check=True
    )
