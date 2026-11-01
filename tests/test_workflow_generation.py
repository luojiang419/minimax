"""正式图片 / 视频提交链路的配置快照契约；推理出口隔离，不调用 GPU。"""

from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app import image_studio as image_module
from app import jobs as video_module
from app.job_store import JobStore
from app.workflow_library import WorkflowLibrary
from tests.test_external_models import weight
from tests.test_image_studio import studio as base_studio

studio = base_studio


def library(tmp_path):
    root = tmp_path / "app"
    (root / "scripts").mkdir(parents=True)
    source = Path(__file__).resolve().parents[1] / "scripts/workflow-models.json"
    (root / "scripts/workflow-models.json").write_bytes(source.read_bytes())
    return WorkflowLibrary(root)


def image_workflow(lib, tmp_path, family="Krea2"):
    names = {
        "Krea2": [
            "krea2_turbo.safetensors",
            "qwen3vl_4b.safetensors",
            "qwen_image_vae.safetensors",
        ],
        "ZImage": [
            "z_image_turbo.safetensors",
            "qwen_3_4b.safetensors",
            "ae.safetensors",
        ],
    }[family]
    components = {}
    for key, category, name in zip(
        ["main", "encoder", "vae"], ["图片主模型", "文本编码器", "VAE"], names
    ):
        file = weight(tmp_path / ("disk-" + key) / name)
        components[key] = lib.register(str(file), family, category)
    return {
        **components,
        "name": "三个目录的图片工作流",
        "family": family,
        "type": "图片",
        "steps": 8,
        "cfg": 1,
        "sampler": "Euler",
        "loras": [],
    }


@pytest.mark.parametrize("family", ["Krea2", "ZImage"])
def test_image_workflow_uses_frozen_paths_and_parameters_and_releases_lease(
    studio, tmp_path, monkeypatch, family
):
    lib = library(tmp_path)
    workflow = image_workflow(lib, tmp_path, family)
    identifier = lib.save_workflow(workflow, apply=True)
    monkeypatch.setattr(image_module, "ROOT_DIR", lib.root)
    snapshot = lib.snapshot("图片", identifier)
    graph = image_module.image_graph(
        snapshot["family"], "probe", 512, 512, 8, 1, [], settings=snapshot["settings"]
    )
    info = {}
    for node in graph.values():
        required = info.setdefault(node["class_type"], {"input": {"required": {}}})[
            "input"
        ]["required"]
        for key, value in node.get("inputs", {}).items():
            if key in {"unet_name", "clip_name", "vae_name", "lora_name"}:
                required.setdefault(key, [[]])[0].append(value)
    studio.comfy._get_json.return_value = info
    queued = []
    studio.executor.submit = lambda *args: queued.append(args)
    created = studio.create(
        image_module.ImageRequest(
            prompt="一只橘猫", workflow_id=identifier, size="512x512"
        )
    )
    assert created["workflow"]["id"] == identifier
    assert created["steps"] == 8
    assert (
        len({str(Path(m["path"]).parent) for m in created["workflow"]["models"]}) == 3
    )
    with pytest.raises(ValueError, match="正在被"):
        lib.remove([workflow["vae"]])
    lib.save_workflow({**workflow, "steps": 24, "cfg": 2}, identifier)
    queued[0][0](*queued[0][1:])
    result = studio.get("jobs", created["id"])
    assert result["status"] == "completed", result
    assert result["workflow"]["steps"] == 8
    assert result["images"][0]["workflow"]["id"] == identifier
    submitted = studio.execute.call_args.args[0]
    assert submitted["6"]["inputs"]["steps"] == 8
    assert submitted["6"]["inputs"]["cfg"] == 1
    assert submitted["2"]["inputs"]["type"] == (
        "krea2" if family == "Krea2" else "lumina2"
    )
    assert not lib.read()["leases"]


def test_incomplete_image_workflow_fails_before_queue(studio, tmp_path, monkeypatch):
    lib = library(tmp_path)
    workflow = image_workflow(lib, tmp_path)
    identifier = lib.save_workflow(workflow)
    lib.remove([workflow["vae"]])
    monkeypatch.setattr(image_module, "ROOT_DIR", lib.root)
    with pytest.raises(HTTPException, match="不可应用"):
        studio.create(image_module.ImageRequest(prompt="x", workflow_id=identifier))
    assert not lib.read()["leases"]
    studio.execute.assert_not_called()


def test_video_submission_freezes_model_paths_and_protects_inflight_models(
    tmp_path, monkeypatch
):
    lib = library(tmp_path)
    components = {}
    for key, category, name in [
        ("main", "视频主模型", "minimax_h3_fl2va.safetensors"),
        ("encoder", "文本编码器", "qwen3vl_32b_minimax_h3.safetensors"),
        ("vae", "VAE", "minimax_h3_video_vae.safetensors"),
        ("audio", "音频 VAE", "minimax_h3_audio_vae.safetensors"),
    ]:
        components[key] = lib.register(
            str(weight(tmp_path / ("disk-" + key) / name)), "H3", category
        )
    workflow = {
        **components,
        "name": "跨目录 H3",
        "family": "H3",
        "type": "视频",
        "route": "FL2VA",
        "steps": 12,
        "cfg": 1,
        "sampler": "Euler",
        "loras": [],
    }
    identifier = lib.save_workflow(workflow, apply=True)
    monkeypatch.setattr(video_module, "ROOT_DIR", lib.root)
    monkeypatch.setattr(video_module, "gpu_memory_total_gb", lambda: 24)
    monkeypatch.setattr(video_module, "acceleration_mode", lambda: "standard")
    monkeypatch.setattr(video_module, "nsfw_enabled", lambda: False)
    import app.config as config
    import app.camera_guide as camera

    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(
        camera, "prepare", lambda request, *args, **kwargs: (request, {})
    )
    comfy = Mock()
    comfy.startup_status.return_value = {}
    monkeypatch.setattr(video_module, "ComfyClient", lambda: comfy)
    manager = video_module.JobManager(
        store=JobStore(tmp_path / "jobs.sqlite3"), library=Mock(), migrate_legacy=False
    )
    manager._executor.shutdown(wait=True)
    future = Future()
    manager._executor = Mock()
    manager._executor.submit.return_value = future
    job = manager.create(
        {
            "mode": "keyframes",
            "prompt": "一只鸟飞过湖面",
            "resolution": "0.2MP 16:9 - 608x352",
            "duration": 2,
            "steps": 12,
            "workflow_id": identifier,
        }
    )
    assert job.workflow["id"] == identifier
    assert len(job.external_models["components"]) == 4
    with pytest.raises(ValueError, match="正在被"):
        lib.remove([workflow["main"]])
    lib.save_workflow({**workflow, "steps": 20}, identifier)
    assert job.workflow["steps"] == 12
    assert manager._store.get(job.id)["workflow"]["steps"] == 12
    future.set_result(None)
    assert not lib.read()["leases"]


def test_failed_apply_does_not_leave_half_created_workflow(tmp_path):
    lib = library(tmp_path)
    workflow = image_workflow(lib, tmp_path)
    lib.remove([workflow["vae"]])
    with pytest.raises(ValueError):
        lib.save_workflow(workflow, apply=True)
    assert not lib.read()["workflows"]


def test_native_h3_defaults_keep_auto_route_after_component_registration(tmp_path):
    lib = library(tmp_path)
    file = weight(lib.comfy / "models/vae/minimax_h3_video_vae_fp16.safetensors")
    # A tiny fixture is not the catalog file: don't bypass the catalog size check.
    native = lib.snapshot("视频", "h3-default")
    assert native["native"] and native["route"] == "auto"
    identifier = lib.register(str(file), "H3", "VAE")
    assert identifier == "h3-vae"
    with pytest.raises(ValueError, match="尚不可用"):
        lib.snapshot("视频", "h3-default")
