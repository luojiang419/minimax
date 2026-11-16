"""不可读的外部权重不得破坏整个 ComfyUI 节点目录。"""
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    fake = types.ModuleType('folder_paths')
    fake.get_filename_list = lambda category: ['builtin.safetensors']
    fake.get_full_path = lambda category, name: 'builtin-path'
    monkeypatch.setitem(sys.modules, 'folder_paths', fake)
    monkeypatch.setenv('MINIMAX_PROJECT_ROOT', str(tmp_path))
    spec = importlib.util.spec_from_file_location('external_io_test', Path(__file__).resolve().parents[1] / 'comfy_extensions/minimax_external_models/__init__.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    good = tmp_path / 'good.safetensors'
    good.write_bytes(b'test')
    bad = tmp_path / 'unreadable.safetensors'
    registry = tmp_path / 'outputs/runtime/external-model-registry.json'
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({'text_encoders': {'external/good.safetensors': str(good), 'external/bad.safetensors': str(bad)}}))
    original = Path.is_file
    reads = []
    def is_file(path):
        if path == bad:
            reads.append(path)
            raise OSError(1117, 'I/O device error')
        return original(path)
    monkeypatch.setattr(Path, 'is_file', is_file)
    return module, fake, registry, good, reads


def test_one_io_error_preserves_builtin_and_other_external_models(bridge):
    module, fake, registry, good, reads = bridge
    before = registry.read_bytes()
    assert fake.get_filename_list('clip') == ['builtin.safetensors', 'external/good.safetensors']
    assert fake.get_full_path('clip', 'external/good.safetensors') == str(good)
    assert fake.get_full_path('clip', 'external/bad.safetensors') is None
    assert registry.read_bytes() == before


def test_node_catalog_does_not_reprobe_bad_disk_for_every_node_and_recovers(bridge, monkeypatch):
    module, fake, registry, good, reads = bridge
    clock = [100.0]
    monkeypatch.setattr(module.time, 'monotonic', lambda: clock[0])
    for _ in range(30):
        assert 'builtin.safetensors' in fake.get_filename_list('text_encoders')
    assert len(reads) == 1
    clock[0] += 31
    fake.get_filename_list('clip')
    assert len(reads) == 2
    # 文件恢复后在下一次短期重试中自动出现，不删除注册信息。
    bad = reads[-1]
    monkeypatch.setattr(Path, 'is_file', lambda path: path in [good, bad])
    clock[0] += 31
    assert 'external/bad.safetensors' in fake.get_filename_list('clip')


def test_gguf_listing_does_not_touch_non_gguf_external_files(bridge):
    module, fake, registry, good, reads = bridge
    assert fake.get_filename_list('clip_gguf') == ['builtin.safetensors']
    assert reads == []
