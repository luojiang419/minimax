"""Krea2 复用真实任务生命周期；推理出口隔离，不下载权重或调用 GPU。"""
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app import image_studio as module
from app.external_models import apply_models
from app.krea_workflow import comfy_prompt
from tests.test_external_models import configured
from tests.test_image_studio import finished, png
from tests.test_image_studio import studio as backend_studio

studio = backend_studio


def install_krea(studio, tmp_path, monkeypatch):
    files, config = configured(tmp_path)
    monkeypatch.setattr(module, 'ROOT_DIR', tmp_path)
    graph = apply_models(comfy_prompt('probe', 512, 512, 1, 1, []), 'krea2', tmp_path)
    info = {}
    for node in graph.values():
        fields = {field: [[value]] for field, value in node.get('inputs', {}).items()
                  if field in {'unet_name', 'clip_name', 'vae_name', 'lora_name'}}
        info[node['class_type']] = {'input': {'required': fields}}
    studio.comfy._get_json.return_value = info
    return files, config


@pytest.mark.parametrize('optimize',[False,True])
def test_krea_job_and_work_keep_model_and_skip_model_download(studio, tmp_path, monkeypatch,optimize):
    from app import image_prompt_optimizer as optimizer
    monkeypatch.setattr(optimizer,'load_assistant_settings',lambda:{'enabled':True})
    monkeypatch.setattr(optimizer,'load_assistant_providers',list)
    install_krea(studio, tmp_path, monkeypatch)
    studio.comfy.prepare_image_models = Mock(side_effect=AssertionError('Krea2 禁止下载权重'))
    result = finished(studio, studio.create(module.ImageRequest(model='krea2', prompt='茶杯', size='512x512', seed=6,optimize_prompt=optimize))['id'])
    assert result['status'] == 'completed', result
    assert result['model'] == result['images'][0]['model'] == 'krea2'
    assert result['steps'] == 8
    graph = studio.execute.call_args.args[0]
    assert graph['2']['inputs']['type'] == 'krea2'
    assert graph['4']['class_type'] == 'CLIPTextEncode'
    assert graph['6']['inputs']['steps'] == 8
    assert graph['4']['inputs']['text']=='茶杯'
    if optimize:
        assert result['prompt_optimizer']=={'source':'original','status':'not_configured'}
        assert result['optimized_prompt'] is None
    studio.comfy.prepare_image_models.assert_not_called()
    studio.comfy.prepare_image_backend.assert_called_once()
    studio.comfy.prepare_external_backend.assert_called_once()


def test_krea_missing_model_is_rejected_before_queue_or_download(studio, tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'ROOT_DIR', tmp_path)
    with pytest.raises(HTTPException, match='未发现模型'):
        studio.create(module.ImageRequest(model='krea2', prompt='x'))
    studio.execute.assert_not_called()
    studio.comfy.prepare_image_models.assert_not_called()


def test_krea_limits_and_style_dependency_are_explicit(studio, tmp_path, monkeypatch):
    import base64
    install_krea(studio, tmp_path, monkeypatch)
    reference = 'data:image/png;base64,' + base64.b64encode(png()).decode()
    with pytest.raises(HTTPException, match='最多 3 张'):
        studio.create(module.ImageRequest(model='krea2', prompt='x', image=[reference] * 4))
    with pytest.raises(HTTPException, match='style_reference'):
        studio.create(module.ImageRequest(model='krea2', prompt='x', image=[reference]))
    with pytest.raises(HTTPException, match='蒙版编辑'):
        studio.create(module.ImageRequest(model='krea2', prompt='x', image=[reference], mask=reference))


def test_queued_job_keeps_submitted_model_paths_after_settings_change(studio, tmp_path, monkeypatch):
    _, config = install_krea(studio, tmp_path, monkeypatch)
    submitted = []
    studio.executor.submit = lambda *args: submitted.append(args)
    job = studio.create(module.ImageRequest(model='krea2', prompt='x', size='512x512'))
    from app.external_models import save_family
    save_family('krea2', {'path': '', 'components': {}, 'loras': []}, tmp_path)
    assert submitted[0][3] == config
    submitted[0][0](*submitted[0][1:])
    assert studio.get('jobs', job['id'])['status'] == 'completed'


def test_krea_prompt_optimizer_uses_model_specific_rules(monkeypatch):
    import json

    from app import image_prompt_optimizer as optimizer
    provider = {'id': 'test', 'name': '测试助手', 'defaultModel': 'test', 'encryptedKey': 'placeholder'}
    monkeypatch.setattr(optimizer, 'load_assistant_providers', lambda: [provider])
    monkeypatch.setattr(optimizer, '_decrypt_assistant_key', lambda _: 'test-only')
    captured = []
    def complete(_stage, body, _vision):
        captured.append(body)
        return json.dumps({'rewritten_prompt': 'A red ceramic mug.', 'wh_ratio': '1:1', 'ratio_follow': ''})
    monkeypatch.setattr(optimizer, '_provider_completion', lambda *_args: complete)
    result = optimizer.optimize_image_prompt('一个红色杯子', [], width=512, height=512, model_family='krea2')
    assert 'Krea-2 Turbo' in captured[0]['messages'][0]['content']
    assert 'official Qwen' not in captured[0]['messages'][0]['content']
    assert result['optimizer']['rule_version'] == 'krea2-pe-v1'
    assert result['optimizer']['official_revision'] is None
