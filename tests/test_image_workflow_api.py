"""外部工作流选择经过真实 HTTP、任务快照和执行图；推理输出隔离。"""
import copy
import json
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import image_studio as module
from app.external_models import atomic_json
from app.image_model_api import parameter_schema
from tests.test_image_studio import studio as backend_studio, png
from tests.test_workflow_center import center as model_center

studio = backend_studio
center = model_center


@pytest.fixture
def client(studio, center, monkeypatch):
    instance, files, preset = center
    data = instance.load()
    data['resources'] = {name: {'path': str(path)} for name, path in zip(['main', 'enc', 'vae'], files)}
    data['defaults']['图片'] = 'preset'
    missing = {**preset, 'id': 'missing', 'name': '未安装组合', 'main': 'unavailable'}
    atomic_json(instance.root/'scripts/workflow-model-catalog.json',
                {**instance.catalog(), 'presets': [preset, missing]})
    atomic_json(instance.file, data)
    # 只隔离推理能力检查，工作流权重映射、参数及任务执行图仍走真实代码。
    monkeypatch.setattr(module, 'ImageStudio', lambda _: studio)
    monkeypatch.setattr(studio, 'status', lambda *args, **kwargs: {'ready': True})
    app = FastAPI()
    module.install_routes(app, Mock())
    with TestClient(app) as api:
        yield api


def test_catalog_has_all_workflows_capabilities_and_no_paths(client, center):
    rows = client.get('/v1/models?type=image').json()['data']
    chosen = next(row for row in rows if row['id'] == 'workflow:preset')
    assert chosen['metadata']['ready'] and chosen['metadata']['default']
    assert chosen['metadata']['max_request_references'] == 0
    assert 'advanced' in chosen['metadata']['parameters']
    assert next(row for row in rows if row['id'] == 'workflow:missing')['metadata']['ready'] is False
    assert str(center[0].root) not in json.dumps(rows)
    assert client.get('/qwen/v1/models').status_code == 200


@pytest.mark.parametrize('model', ['workflow:preset', 'preset', 'krea2'])
def test_json_routes_model_and_sampling_into_graph_without_mutating_center(client, studio, center, model):
    previous = copy.deepcopy(center[0].load())
    result = client.post('/v1/images/generations', json={'model': model, 'prompt': '茶杯', 'size': '512x512',
        'steps': 6, 'seed': 42, 'cfg': 2.5, 'sampler_name': 'euler_ancestral', 'scheduler': 'beta', 'denoise': .8})
    assert result.status_code == 200, result.text
    assert result.json()['workflow']['id'] == 'preset'
    graph = studio.execute.call_args.args[0]
    sampler = next(node['inputs'] for node in graph.values() if node['class_type'] == 'KSampler')
    assert {key: sampler[key] for key in ['steps', 'seed', 'cfg', 'sampler_name', 'scheduler', 'denoise']} == {
        'steps': 6, 'seed': 42, 'cfg': 2.5, 'sampler_name': 'euler_ancestral', 'scheduler': 'beta', 'denoise': .8}
    job = studio.get('jobs', result.json()['job_id'])
    assert job['workflow_settings']['components']['model'] == str(center[1][0])
    assert job['sampling']['main']['cfg'] == 2.5
    assert center[0].load() == previous


def test_multipart_workflow_id_and_nested_sampling_share_json_contract(client, studio):
    # 此项只验证 multipart 契约；参考 LoRA 执行图另由 Krea 测试覆盖。
    from unittest.mock import patch
    from app.krea_workflow import comfy_prompt
    graph = comfy_prompt('x', 512, 512, 6, 8, [])
    with patch.object(module, 'image_graph', return_value=graph):
        result = client.post('/qwen/v1/images/edits', data={'prompt': '茶杯', 'workflow_id': 'preset', 'steps': '6', 'seed': '8',
            'advanced': json.dumps({'main': {'cfg': 3, 'scheduler': 'beta'}})},
            files={'image[]': ('reference.png', png(), 'image/png')})
    assert result.status_code == 200, result.text
    assert result.json()['workflow']['id'] == 'preset'
    assert result.json()['sampling']['main'] == {'cfg': 3, 'scheduler': 'beta'}
    assert studio.get('jobs', result.json()['job_id'])['reference_count'] == 1


@pytest.mark.parametrize('body', [
    {'model': 'workflow:missing'}, {'model': 'workflow:unknown'},
    {'model': 'workflow:preset', 'workflow_id': 'missing'},
    {'model': 'workflow:preset', 'sampler_name': 'invalid'},
    {'model': 'workflow:preset', 'advanced': {'secondary': {'steps': 2}}},
    {'model': 'workflow:preset', 'cfg': 31},
    {'model': 'workflow:preset', 'extra_body': {'cfg': 'invalid'}},
])
def test_bad_workflows_and_parameters_never_submit(client, studio, body):
    result = client.post('/v1/images/generations', json={'prompt': 'x', **body})
    assert result.status_code == 422, result.text
    studio.execute.assert_not_called()


def test_recipe_schema_does_not_offer_unsupported_main_denoise():
    schema = parameter_schema({'recipe': 'krea', 'steps': 8, 'cfg': 1})
    assert 'denoise' not in schema
    assert 'denoise' in schema['advanced']['properties']['secondary']['properties']


def test_registered_runtime_follows_current_core_overlay(tmp_path, monkeypatch):
    from app import workflow_runtime as runtime
    old = {'compatibility': 'old-core', 'custom_nodes': 'keep-nodes', 'python_packages': 'keep-packages'}
    atomic_json(tmp_path/'config/workflow-extensions.json', old)
    atomic_json(tmp_path/'scripts/h3-dependencies.json', {'version': 'current'})
    monkeypatch.setattr(runtime, 'validate_profile', lambda data: data)
    monkeypatch.setattr('app.h3_dependencies.load_manifest', lambda root: {'version': 'current'})
    monkeypatch.setattr('app.h3_dependencies.backend_python_path', lambda root, manifest: tmp_path/'current-core')
    current = runtime.profile(tmp_path)
    assert current == {**old, 'compatibility': str(tmp_path/'current-core')}
    assert json.loads((tmp_path/'config/workflow-extensions.json').read_text()) == old


def test_workbench_legacy_selection_stays_separate_from_external_family_alias(client, studio, tmp_path):
    from tests.test_external_models import configured
    configured(tmp_path)
    # 外部家族别名跟随模型中心；工作台明确选择原生模型时保留旧配置。
    external = client.post('/v1/images/generations', json={'model': 'krea2', 'prompt': '茶杯', 'size': '512x512'})
    assert external.status_code == 200, external.text
    assert external.json()['workflow']['id'] == 'preset'
    internal = client.post('/api/image-studio/jobs', json={
        'workflow_id': '__legacy__', 'model': 'krea2', 'prompt': '茶杯', 'size': '512x512', 'steps': 6})
    assert internal.status_code == 202, internal.text
    from tests.test_image_studio import finished
    job = finished(studio, internal.json()['id'])
    assert job['status'] == 'completed', job
    assert job['workflow'] is None and job['model'] == 'krea2' and job['steps'] == 6


def test_workbench_explicit_choice_and_default_keep_original_task_routes(client, studio):
    from tests.test_image_studio import finished
    for values in ({}, {'workflow_id': 'preset', 'model': 'qwen-image-2.1'}):
        result = client.post('/api/image-studio/jobs', json={'prompt': '茶杯', 'size': '512x512', **values})
        assert result.status_code == 202, result.text
        job = finished(studio, result.json()['id'])
        assert job['status'] == 'completed' and job['workflow']['id'] == 'preset'
        assert client.get('/api/image-studio/jobs/' + job['id']).json()['status'] == 'completed'
        assert client.get(job['images'][0]['url']).status_code == 200
    videos = client.get('/v1/models?type=video').json()['data']
    assert [item['id'] for item in videos] == ['minimax-h3']
