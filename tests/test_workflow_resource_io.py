"""单个离线/故障模型路径不能阻断其他资源注册和查询。"""
import hashlib
from pathlib import Path

import pytest

from app.external_models import atomic_json
from tests.test_workflow_center import center as center, import_all, weight


@pytest.mark.parametrize('failure', ['existence', 'metadata'])
def test_unreadable_model_does_not_block_other_resources(center, monkeypatch, failure):
    instance = import_all(center)
    broken = center[1][0]
    original_is_file, original_stat = Path.is_file, Path.stat

    def is_file(path):
        if path == broken:
            if failure == 'existence':
                raise OSError(1117, 'I/O device error')
            return True
        return original_is_file(path)

    def stat(path, *args, **kwargs):
        if path == broken:
            raise OSError(1117, 'I/O device error')
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'is_file', is_file)
    if failure == 'metadata':
        monkeypatch.setattr(Path, 'stat', stat)
    before = instance.load()
    resources = instance.resources()
    assert not resources['main']['ready']
    assert resources['main']['state'] == '读取失败'
    assert 'I/O device error' in resources['main']['availability_error']
    assert resources['enc']['ready'] and resources['vae']['ready']

    path = weight(instance.root/'new', 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors',
                  key='diffusion_model.blocks.0.attn.lora_A.weight')
    catalog = instance.catalog()
    catalog['resources'].append({'id': 'ref-turbo', 'name': 'Ref2VA Turbo4', 'filename': path.name,
        'family': 'H3', 'category': 'LoRA', 'category_dir': 'loras', 'bytes': path.stat().st_size,
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    assert instance.register(path, family='H3', role='lora')['ids'] == ['ref-turbo']
    assert instance.resources()['ref-turbo']['ready']
    assert instance.load()['defaults'] == before['defaults']
