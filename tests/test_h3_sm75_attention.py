"""SM75 使用标准注意力，覆盖配置、显式工作流与节点检查。"""
import json
from types import SimpleNamespace

import pytest

from app import config, h3_memory
from app.comfy_client import ComfyClient
from app.h3_auto_acceleration import ensure_policy
from app.h3_workflow import H3Request, build_prompt


@pytest.fixture
def sm75(monkeypatch):
    monkeypatch.setattr(h3_memory, 'gpu_compute_capability', lambda: (7, 5))
    monkeypatch.delenv('MINIMAX_ACCELERATION_MODE', raising=False)
    monkeypatch.delenv('MINIMAX_SAGE_ATTENTION_ENABLED', raising=False)


@pytest.mark.parametrize('reported,expected', [('7.5\n', (7, 5)), ('8.9\n', (8, 9))])
def test_device_capability_comes_from_nvidia_smi(monkeypatch, reported, expected):
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(stdout=reported)
    monkeypatch.setattr(h3_memory.subprocess, 'run', run)
    h3_memory.gpu_compute_capability.cache_clear()
    try:
        assert h3_memory.gpu_compute_capability() == expected
        assert h3_memory.gpu_compute_capability() == expected
        assert calls == [['nvidia-smi', '--query-gpu=compute_cap', '--format=csv,noheader']]
    finally:
        h3_memory.gpu_compute_capability.cache_clear()


@pytest.mark.parametrize('requested,effective', [
    ('sage_attention', 'standard'), ('turbo_8step_sage', 'turbo_8step'),
    ('standard', 'standard'), ('turbo_8step', 'turbo_8step'), ('vsa_4step', 'vsa_4step'),
])
def test_sm75_settings_keep_saved_preference(sm75, tmp_path, requested, effective):
    path = tmp_path / 'settings.json'
    saved = json.dumps({'acceleration_mode': requested})
    path.write_text(saved, encoding='utf-8')
    assert config.acceleration_mode(path) == effective
    assert path.read_text(encoding='utf-8') == saved


@pytest.mark.parametrize('capability', [(8, 0), (8, 6), (8, 9), (9, 0), (12, 0), (12, 1), None])
def test_other_x64_devices_keep_existing_mode(monkeypatch, capability):
    monkeypatch.setattr(h3_memory, 'gpu_compute_capability', lambda: capability)
    assert config.compatible_acceleration_mode('sage_attention') == 'sage_attention'
    assert config.compatible_acceleration_mode('turbo_8step_sage') == 'turbo_8step_sage'


def test_sm75_default_and_environment_modes(sm75, tmp_path, monkeypatch):
    path = tmp_path / 'missing.json'
    assert config.acceleration_mode(path) == 'standard'
    monkeypatch.setenv('MINIMAX_SAGE_ATTENTION_ENABLED', 'true')
    assert config.acceleration_mode(path) == 'standard'
    monkeypatch.setenv('MINIMAX_ACCELERATION_MODE', 'turbo_8step_sage')
    assert config.acceleration_mode(path) == 'turbo_8step'


@pytest.mark.parametrize('requested,turbo', [('sage_attention', False), ('turbo_8step_sage', True)])
def test_sm75_explicit_graph_keeps_specs_and_turbo(sm75, requested, turbo):
    request = H3Request(mode='keyframes', prompt='A red apple.',
                        resolution='0.2MP 16:9 - 608x352', duration=2, steps=8, seed=42)
    graph = build_prompt(request, acceleration_mode=requested, nsfw_enabled=False)
    assert all(node['class_type'] != config.SAGE_ATTENTION_NODE_CLASS for node in graph.values())
    assert graph['16']['inputs']['model'] == (['7', 0] if turbo else ['6', 0])
    assert graph['9']['inputs']['steps'] == 8
    assert (graph['104']['inputs']['width'], graph['104']['inputs']['height']) == (608, 352)
    if turbo:
        assert graph['7']['class_type'] == config.TURBO_LORA_NODE_CLASS
        assert graph['7']['inputs']['lora_name'] == config.TURBO_LORA_MODEL


def test_sm75_node_check_does_not_require_sage_node(sm75, monkeypatch):
    names = ['MiniMaxH3ImageToVideo', 'MiniMaxH3ReferenceToVideo', 'UNETLoader',
             'CLIPLoader', 'VAELoader', 'VAEDecodeAudio', 'CreateVideo', 'SaveVideo',
             config.UNBOUNDED_SCHEDULER_NODE_CLASS]
    client = ComfyClient()
    monkeypatch.setattr(client, '_get_json', lambda *_: {name: {} for name in names})
    monkeypatch.setattr('app.external_models.load_settings', lambda *_: {'h3': {'components': {}}})
    result = client.check_h3_nodes(acceleration_mode='sage_attention', nsfw_enabled=False)
    assert result['ok'] and result['acceleration_mode'] == 'standard'
    assert not result['sage_attention_enabled']


def test_sm75_policy_reports_effective_mode_without_overwriting_selection(sm75, tmp_path):
    path = tmp_path / 'config/control-panel-settings.json'
    path.parent.mkdir()
    path.write_text(json.dumps({'acceleration_mode': 'sage_attention'}), encoding='utf-8')
    state = ensure_policy(tmp_path, vram_gb=22)
    assert state['applied_mode'] == 'sage_attention' and state['effective_mode'] == 'standard'
    assert json.loads(path.read_text())['acceleration_mode'] == 'sage_attention'
