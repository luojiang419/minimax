"""8GB/32GB启动策略及多参考专用适配器的完整任务快照。"""
import copy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from unittest.mock import Mock

import pytest

from app.comfy_client import ComfyClient, _build_comfy_command
from app.external_models import apply_models, atomic_json
from app.h3_memory import low_ram_launch_args
from app.h3_workflow import build_prompt, sanitize_request
from app.workflow_center import Center
from app.job_store import JobStore
from tests.test_workflow_center import weight

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("gpu", "ram", "enabled"), [
    (8, 32, True), (7.99, 31.9, True), (8, 16, True),
    (8, 64, False), (8, 128, False), (8.6, 32, True), (12, 32, True), (12.6, 32, False), (16, 32, False), (None, 32, False), (8, None, False),
])
def test_ram_streaming_only_for_small_gpu_and_ram(gpu, ram, enabled):
    args = low_ram_launch_args(gpu, ram)
    assert ("--disable-pinned-memory" in args) == enabled
    assert ("--fast-disk" in args) == enabled
    assert "--lowvram" not in args  # 不强迫大型文本编码器改为CPU推理。


@pytest.mark.skipif(os.name != "nt", reason="Windows启动策略")
def test_launch_preserves_reserve_and_adds_small_machine_policy():
    with patch("app.h3_memory.gpu_memory_total_gb", return_value=8), \
         patch("app.comfy_client.psutil.virtual_memory", return_value=SimpleNamespace(total=32 * 1024 ** 3)), \
         patch("app.comfy_client.comfy_vram_reserve_gb", return_value=2.0):
        command = _build_comfy_command()
    assert "--disable-pinned-memory" in command
    assert "--fast-disk" in command
    assert command[command.index("--async-offload") + 1] == "2"
    assert command[-4:] == ["--reserve-vram", "2", "--vram-headroom", "2"]


@pytest.mark.parametrize("workflow_id", ["h3-ref-turbo4-flow"])
def test_catalog_profile_resolves_and_applies_ref2va_components(tmp_path, workflow_id, monkeypatch):
    full = json.loads((ROOT / "scripts/workflow-model-catalog.json").read_text(encoding="utf-8"))
    preset = copy.deepcopy(next(w for w in full["presets"] if w["id"] == workflow_id))
    assert preset["route"] == "REF2VA"
    wanted = {preset[k] for k in ("main", "encoder", "vae", "audio")} | {item["id"] for item in preset["loras"]}
    resources = [copy.deepcopy(r) for r in full["resources"] if r["id"] in wanted]
    paths = []
    for item in resources:
        key = "diffusion_model.blocks.0.attn.lora_A.weight" if item["category"] == "LoRA" else "test.weight"
        path = weight(tmp_path / "fixtures" / item["category_dir"], item["filename"], key)
        item.update(bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        paths.append(path)
    atomic_json(tmp_path / "scripts/workflow-model-catalog.json", {"resources": resources, "presets": [preset]})
    center = Center(tmp_path, model_root=tmp_path / "backend/models")
    for path in paths:
        center.register(path)
    resolved = center.resolve(workflow_id, "视频", mode="references")
    assert resolved["steps"] == preset["steps"]
    request = sanitize_request({"mode": "references", "prompt": "Two women beside a pool.", "duration": 5,
                               "resolution": "0.4MP 16:9 - 864x480", "steps": resolved["steps"], "seed": 42,
                               "reference_images": ["one.jpg", "two.jpg", "three.jpg"]})
    graph = apply_models(build_prompt(request, acceleration_mode="sage_attention", nsfw_enabled=False),
                         "h3", tmp_path, settings=resolved["settings"])
    assert "ref2va" in graph["6"]["inputs"]["unet_name"].lower()
    assert graph["17"]["inputs"]["sampler_name"] == "euler"
    assert graph["9"]["inputs"]["scheduler"] == "simple"
    assert graph["9"]["inputs"]["steps"] == preset["steps"]
    adapters = [node["inputs"]["lora_name"] for node in graph.values() if node["class_type"] == "LoraLoaderModelOnly"]
    assert len(adapters) == 1
    assert "fl2v" not in adapters[0].lower()
    assert graph["104"]["inputs"]["ref_image_size"] == "match"
    assert len([key for key in graph["104"]["inputs"] if key.startswith("ref_images.")]) == 3
    with pytest.raises(ValueError, match="仅适用于参考素材"):
        center.resolve(workflow_id, "视频", mode="keyframes")
    # 正式提交入口不能重新添加强制分块后把已验证的Sage路径改成standard。
    import app.jobs as jobs
    monkeypatch.setattr('app.workflow_center.Center.resolve', lambda *_a, **_kw: copy.deepcopy(resolved))
    monkeypatch.setattr(jobs, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr('app.config.OUTPUT_DIR', tmp_path/'outputs')
    monkeypatch.setattr(jobs, 'gpu_memory_total_gb', lambda: 8)
    monkeypatch.setattr(jobs, 'acceleration_mode', lambda: 'turbo_8step_sage')
    monkeypatch.setattr(jobs, 'nsfw_enabled', lambda: False)
    manager = jobs.JobManager(store=JobStore(tmp_path/'jobs.sqlite3'), library=Mock(), migrate_legacy=False)
    manager._comfy = Mock(); manager._comfy.startup_status.return_value = {}
    manager._comfy.supports_reference_streaming.return_value = True
    manager._executor.shutdown(); manager._executor = Mock()
    payload = {'mode': 'references', 'workflow_id': workflow_id, 'prompt': request.prompt,
               'resolution': request.resolution, 'duration': 5, 'reference_images': list(request.reference_images)}
    job = manager.create(payload)
    submitted = manager._executor.submit.call_args.args
    assert job.acceleration_mode == 'sage_attention'
    assert submitted[3].memory_chunk_rows is None
    assert not any(node['class_type'] == 'H3MemoryOptimization' for node in submitted[2].values())
    # 更长请求仍采用原有显存保护，没有悄悄改写用户的时长。
    longer = manager.create({**payload, 'duration': 6})
    submitted = manager._executor.submit.call_args.args
    assert longer.acceleration_mode == 'standard'
    assert submitted[3].duration == 6 and submitted[3].memory_chunk_rows == 2048
    assert any(node['class_type'] == 'H3MemoryOptimization' for node in submitted[2].values())
    manager._comfy.supports_reference_streaming.return_value = False
    conservative = manager.create(payload)
    assert conservative.acceleration_mode == 'standard'
    assert manager._executor.submit.call_args.args[3].memory_chunk_rows == 2048
    from app.h3_memory import use_reference_streaming
    resolved['settings']['director'] = 'slop'
    assert not use_reference_streaming(request, resolved, 8, 'sage_attention')
    resolved['settings'].pop('director')
    resolved['settings']['components']['audio_vae'] = 'custom_audio_vae.safetensors'
    assert not use_reference_streaming(request, resolved, 8, 'sage_attention')


@pytest.mark.parametrize(('version', 'gpu', 'expected'), [
    ('2.11.0+cu130', 'NVIDIA GeForce RTX 3070 Ti', True),
    ('2.11.0+cu128', 'NVIDIA GeForce RTX 3070 Ti', False),
    ('2.11.0+cu130', 'NVIDIA GeForce RTX 2070 SUPER', False),
    ('2.11.0+cu130', 'NVIDIA Quadro RTX 4000', False),
    ('2.11.0+cu130', 'NVIDIA GeForce RTX 4070 Ti SUPER', True),
    ('unknown', 'NVIDIA GeForce RTX 3070 Ti', False),
])
def test_streaming_checks_actual_backend_runtime(version, gpu, expected):
    client = ComfyClient.__new__(ComfyClient)
    client._get_json = Mock(return_value={'system': {'pytorch_version': version}, 'devices': [{'name': gpu}]})
    assert client.supports_reference_streaming() is expected
