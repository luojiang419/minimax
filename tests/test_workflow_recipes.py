"""多阶段图的输入绑定、Base/Turbo 独立性及运行环境失效保护。"""
import copy
from pathlib import Path

import pytest

from app.external_models import atomic_json
from app.workflow_recipes import build, normalize_advanced
from app.workflow_center import Center

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('recipe,secondary,main_steps', [('krea', '842', 8), ('zit-i2i', '484', 9), ('zib-zit', '638', 17)])
def test_advanced_stages_reach_their_own_nodes_without_mutating_settings(tmp_path, monkeypatch, recipe, secondary, main_steps):
    monkeypatch.setattr('app.workflow_recipes.alias_path', lambda category, path, root: path)
    value = settings(tmp_path, recipe)
    value['advanced'] = {'main': {'sampler_name': 'euler', 'cfg': 2.5},
                         'secondary': {'steps': 20, 'cfg': 1.5},
                         'upscale': {'steps': 7, 'denoise': .35}}
    before = copy.deepcopy(value)
    graph = build(ROOT, value, 'portrait', 512, 640, main_steps, 42, ['reference.png'])
    main = '483' if recipe == 'zit-i2i' else '599'
    assert graph[main]['inputs']['steps'] == main_steps
    assert graph[main]['inputs']['sampler_name'] == 'euler' and graph[main]['inputs']['cfg'] == 2.5
    assert graph[secondary]['inputs']['steps'] == 20 and graph[secondary]['inputs']['cfg'] == 1.5
    if recipe == 'zib-zit':
        assert graph[secondary]['inputs']['start_at_step'] == 9
    upscale = next(n['inputs'] for n in graph.values() if n['class_type'] == 'UltimateSDUpscale')
    assert upscale['steps'] == 7 and upscale['denoise'] == .35
    assert value == before


@pytest.mark.parametrize('advanced', [
    {'secondary': {'steps': 10}}, {'main': {'steps': 10}}, {'main': {'denoise': float('nan')}},
    {'main': {'cfg': True}}, {'main': {'sampler_name': 'invented'}}, {'main': {'cfg': 2}},
])
def test_h3_advanced_rejects_nonexistent_stages_and_invalid_parameters(advanced):
    with pytest.raises(ValueError):
        normalize_advanced(advanced, family='H3')


def test_default_h3_excluded_and_recipe_step_ranges_validated():
    with pytest.raises(ValueError, match='默认 H3'):
        normalize_advanced({'main': {'scheduler': 'beta'}}, family='H3', default_h3=True)
    with pytest.raises(ValueError, match='起止步数'):
        normalize_advanced({'main': {'end_at_step': 9}}, family='ZImage', recipe='zit-i2i', steps=8)
    with pytest.raises(ValueError):
        normalize_advanced({'secondary': {'steps': 1.5}}, family='Krea2', recipe='krea', steps=8)
    with pytest.raises(ValueError, match='起止步数'):
        normalize_advanced({'main': {'start_at_step': 8}}, family='ZImage', recipe='zit-i2i', steps=9)


def settings(tmp_path, recipe):
    components = {}
    for role in ('model', 'base_model', 'clip', 'vae'):
        path = tmp_path / (role + '.safetensors'); path.write_bytes(b'fixture')
        components[role] = str(path)
    style = tmp_path / 'krea2_style_reference.safetensors'; style.write_bytes(b'fixture')
    components['style'] = str(style)
    resources = {}
    for id in ('extra-0-4x-clearrealityv1', 'upscale-ultrasharp', 'upscale-nomos'):
        path = tmp_path / (id + '.pth'); path.write_bytes(b'fixture'); resources[id] = str(path)
    style = tmp_path / 'krea2_style_reference.safetensors'; style.write_bytes(b'fixture')
    components['style'] = str(style)
    directory = tmp_path / 'any-disk/any-name'; directory.mkdir(parents=True, exist_ok=True)
    resources['florence-promptgen'] = str(directory)
    return {'recipe': recipe, 'components': components, 'recipe_resources': resources, 'loras': [], 'workflow_cfg': 1}


def test_recipes_automatically_switch_between_text_and_reference_graphs(tmp_path, monkeypatch):
    import app.workflow_recipes as module
    monkeypatch.setattr(module, 'alias_path', lambda category, path, root: path)

    krea_text = build(ROOT, settings(tmp_path, 'krea'), 'text only', 512, 640, 8, 42, [])
    krea_reference = build(ROOT, settings(tmp_path, 'krea'), 'keep the outfit', 512, 640, 8, 42, ['ref.png'])
    assert 'workbench_reference_encode' not in krea_text
    assert krea_reference['workbench_reference_encode']['inputs']['image1'] == ['workbench_reference_image_1', 0]
    assert krea_reference['599']['inputs']['model'] == ['workbench_reference_sampling', 0]

    zit_text = build(ROOT, settings(tmp_path, 'zit-i2i'), 'text only', 512, 640, 9, 42, [])
    zit_reference = build(ROOT, settings(tmp_path, 'zit-i2i'), 'keep the outfit', 512, 640, 9, 42, ['ref.png'])
    assert zit_text['483']['inputs']['latent_image'] == ['workbench_text_latent', 0]
    assert '495' not in zit_text and zit_text['45']['inputs']['text'] == 'text only'
    assert zit_reference['492']['inputs']['image'] == 'ref.png'

    zib_text = build(ROOT, settings(tmp_path, 'zib-zit'), 'text only', 512, 640, 17, 42, [])
    zib_reference = build(ROOT, settings(tmp_path, 'zib-zit'), 'keep the outfit', 512, 640, 17, 42, ['ref.png'])
    assert zib_text['599']['inputs']['latent_image'] == ['698', 0]
    assert zib_reference['599']['inputs']['latent_image'] == ['workbench_reference_latent', 0]
    assert zib_reference['599']['inputs']['start_at_step'] == 5


def test_basic_zimage_automatically_uses_reference_latent_when_supplied():
    from app.zimage_workflow import comfy_prompt

    text = comfy_prompt('text only', 512, 640, 8, 42, [])
    reference = comfy_prompt('keep the scene', 512, 640, 8, 42, ['ref.png'])
    assert text['6']['inputs']['latent_image'] == ['5', 0]
    assert reference['6']['inputs']['latent_image'] == ['22', 0]
    assert reference['20']['inputs']['image'] == 'ref.png'
    assert reference['6']['inputs']['denoise'] == .72


def test_two_models_keep_independent_paths_and_lora_only_reaches_turbo(tmp_path, monkeypatch):
    import app.workflow_recipes as module
    monkeypatch.setattr(module, 'alias_path', lambda category, path, root: path)
    value = settings(tmp_path, 'zib-zit');value['loras'] = [{'path': 'custom.safetensors', 'strength': .6}]
    before = copy.deepcopy(value)
    graph = build(ROOT, value, 'a new prompt', 512, 640, 17, 123, [])
    assert graph['668']['inputs']['unet_name'] != graph['673']['inputs']['unet_name']
    assert graph['671']['inputs']['model'] == ['668', 0]
    assert graph['750']['inputs']['model'] == ['workbench_lora_0', 0]
    assert graph['workbench_lora_0']['inputs']['model'] == ['673', 0]
    assert graph['698']['inputs']['width'] == 512 and graph['698']['inputs']['height'] == 640
    assert graph['627']['inputs']['text'] == 'a new prompt'
    assert graph['599']['inputs']['steps'] == 17 and graph['638']['inputs']['steps'] == 11
    assert value == before
    assert [n['class_type'] for n in graph.values()].count('SaveImage') == 1
    assert graph['8']['class_type'] == 'SaveImage'


def test_image_to_image_keeps_caption_encode_two_samplers_and_tiles(tmp_path, monkeypatch):
    import app.workflow_recipes as module
    monkeypatch.setattr(module, 'alias_path', lambda category, path, root: path)
    graph = build(ROOT, settings(tmp_path, 'zit-i2i'), 'maintain the blue jacket', 512, 640, 9, 42, ['uploaded.png'])
    assert graph['492']['inputs']['image'] == 'uploaded.png'
    assert graph['500']['inputs']['value'] == 'maintain the blue jacket'
    assert graph['493']['class_type'] == 'VAEEncode'
    assert graph['499']['class_type'] == 'Florence2Run'
    assert graph['495']['class_type'] == 'MiniMaxLocalFlorence2'
    assert graph['495']['inputs']['model_directory'].endswith('any-name')
    assert graph['483']['inputs']['end_at_step'] == 7
    assert graph['484']['inputs']['start_at_step'] == 4
    assert graph['170']['class_type'] == 'UltimateSDUpscale'
    assert graph['170']['inputs']['tile_width'] == 768


@pytest.mark.parametrize('recipe, sampler', [('krea', '599'), ('zit-i2i', '483'), ('zib-zit', '599')])
@pytest.mark.parametrize('seed', [0, 1125899906842624, 6972407277605048, 2**53-1, 2**63-1])
def test_large_seeds_reach_samplers_without_rgthree_limits(tmp_path, monkeypatch, recipe, sampler, seed):
    import app.workflow_recipes as module
    monkeypatch.setattr(module, 'alias_path', lambda category, path, root: path)
    value = settings(tmp_path, recipe)
    graph = build(ROOT, value, 'reproducible portrait', 512, 640, 8, seed, ['reference.png'])
    assert graph[sampler]['inputs']['noise_seed'] == seed
    assert not any(node['class_type'] == 'Seed (rgthree)' for node in graph.values())
    for node in graph.values():
        for item in node['inputs'].values():
            if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str):
                assert item[0] in graph
        if node['class_type'] == 'UltimateSDUpscale':
            assert node['inputs']['seed'] == seed + 2
    if recipe == 'zib-zit':
        assert graph['638']['inputs']['noise_seed'] == seed + 1
    assert graph == build(ROOT, value, 'reproducible portrait', 512, 640, 8, seed, ['reference.png'])


def test_recipe_cannot_become_ready_without_registered_runtime(tmp_path):
    catalog = {'resources': [], 'presets': [{'id': 'r', 'name': 'Recipe', 'type': '图片', 'family': 'Krea2',
        'recipe': 'krea', 'prompt_skill': '', 'supported': True, 'loras': []}]}
    atomic_json(tmp_path/'scripts/workflow-model-catalog.json', catalog)
    c = Center(tmp_path, model_root=tmp_path/'models')
    assert not c.workflows()[0]['ready'] and not c.workflows()[0]['runtime_ready']
    with pytest.raises(ValueError, match='扩展工作流运行环境'):
        c.resolve('r', '图片')
    with pytest.raises(ValueError, match='不兼容'):
        c.save_workflow({'name': 'invalid', 'family': 'H3', 'recipe': 'krea'})


def test_florence_loader_uses_registered_directory_and_rejects_other_paths(tmp_path, monkeypatch):
    import importlib.util
    import sys
    import types
    from unittest.mock import Mock
    folder = types.SimpleNamespace(get_filename_list=lambda *_: [], get_full_path=lambda *_: None)
    monkeypatch.setitem(sys.modules, 'folder_paths', folder)
    spec = importlib.util.spec_from_file_location('recipe_external_bridge', ROOT/'comfy_extensions/minimax_external_models/__init__.py')
    bridge = importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
    directory = tmp_path/'external-disk/arbitrary-directory';directory.mkdir(parents=True)
    (directory/'model.safetensors').write_bytes(b'fixture')
    bridge._registry = tmp_path/'registry.json'
    atomic_json(bridge._registry, {'llm_directories': {'external/registered': str(directory)}})
    provider = types.SimpleNamespace(__module__='recipe_florence_provider')
    loader = Mock(return_value=('patcher', 'processor'))
    monkeypatch.setitem(sys.modules, 'nodes', types.SimpleNamespace(NODE_CLASS_MAPPINGS={'DownloadAndLoadFlorence2Model': provider}))
    monkeypatch.setitem(sys.modules, 'recipe_florence_provider', types.SimpleNamespace(load_florence2=loader))
    monkeypatch.setitem(sys.modules, 'torch', types.SimpleNamespace(float16='fp16', bfloat16='bf16', float32='fp32'))
    result = bridge.MiniMaxLocalFlorence2().load('external/registered', 'fp16')
    assert result[0]['patcher'] == 'patcher'
    loader.assert_called_once_with(str(directory), 'fp16')
    with pytest.raises(ValueError, match='未登记'):
        bridge.MiniMaxLocalFlorence2().load(str(directory), 'fp16')


def test_extension_client_never_adopts_an_unowned_backend(tmp_path, monkeypatch):
    import sys
    from unittest.mock import Mock
    from app.workflow_runtime import RecipeClient, available
    from app.comfy_client import ComfyError
    settings = {'schema': 1, 'port': 18191, 'python': sys.executable, 'project_root': str(tmp_path)}
    for key in ('custom_nodes', 'python_packages', 'models', 'compatibility'):
        path = tmp_path/key;path.mkdir();settings[key] = str(path)
    for name in ('rgthree-comfy', 'ComfyUI_UltimateSDUpscale', 'ComfyUI-Florence2'):
        path = tmp_path/'custom_nodes'/name;path.mkdir();(path/'__init__.py').write_text('')
    bridge = tmp_path/'comfy_extensions/minimax_external_models';bridge.mkdir(parents=True);(bridge/'__init__.py').write_text('')
    atomic_json(tmp_path/'config/workflow-extensions.json', settings)
    assert available(tmp_path)
    client = RecipeClient(tmp_path);client._get_json = Mock(return_value={})
    with pytest.raises(ComfyError, match='其他后端占用'):
        client.ensure_running()
    import psutil
    import types
    atomic_json(tmp_path/'outputs/runtime/workflow-backend/process.json', {'pid': 123, 'created': 456})
    monkeypatch.setattr(psutil, 'Process', lambda *_: types.SimpleNamespace(pid=123, create_time=lambda: 456, cmdline=lambda: ['app.workflow_runtime']))
    monkeypatch.setattr(psutil, 'net_connections', lambda **_: [types.SimpleNamespace(pid=999, status=psutil.CONN_LISTEN, laddr=types.SimpleNamespace(port=18191))])
    with pytest.raises(ComfyError, match='归属与登记进程不一致'):
        client.ensure_running()
    (tmp_path/'custom_nodes/ComfyUI-Florence2/__init__.py').unlink()
    assert not available(tmp_path)


def test_recipes_automatically_switch_between_text_and_reference_graphs(tmp_path, monkeypatch):
    import app.workflow_recipes as module
    monkeypatch.setattr(module, 'alias_path', lambda category, path, root: path)

    krea_text = build(ROOT, settings(tmp_path, 'krea'), 'text only', 512, 640, 8, 42, [])
    krea_reference = build(ROOT, settings(tmp_path, 'krea'), 'keep the outfit', 512, 640, 8, 42, ['ref.png'])
    assert 'workbench_reference_encode' not in krea_text
    assert krea_reference['workbench_reference_encode']['inputs']['image1'] == ['workbench_reference_image_1', 0]
    assert krea_reference['599']['inputs']['model'] == ['workbench_reference_sampling', 0]

    zit_text = build(ROOT, settings(tmp_path, 'zit-i2i'), 'text only', 512, 640, 9, 42, [])
    zit_reference = build(ROOT, settings(tmp_path, 'zit-i2i'), 'keep the outfit', 512, 640, 9, 42, ['ref.png'])
    assert zit_text['483']['inputs']['latent_image'] == ['workbench_text_latent', 0]
    assert '495' not in zit_text and zit_text['45']['inputs']['text'] == 'text only'
    assert zit_reference['492']['inputs']['image'] == 'ref.png'

    zib_text = build(ROOT, settings(tmp_path, 'zib-zit'), 'text only', 512, 640, 17, 42, [])
    zib_reference = build(ROOT, settings(tmp_path, 'zib-zit'), 'keep the outfit', 512, 640, 17, 42, ['ref.png'])
    assert zib_text['599']['inputs']['latent_image'] == ['698', 0]
    assert zib_reference['599']['inputs']['latent_image'] == ['workbench_reference_latent', 0]
    assert zib_reference['599']['inputs']['start_at_step'] == 5


def test_basic_zimage_automatically_uses_reference_latent_when_supplied():
    from app.zimage_workflow import comfy_prompt

    text = comfy_prompt('text only', 512, 640, 8, 42, [])
    reference = comfy_prompt('keep the scene', 512, 640, 8, 42, ['ref.png'])
    assert text['6']['inputs']['latent_image'] == ['5', 0]
    assert reference['6']['inputs']['latent_image'] == ['22', 0]
    assert reference['20']['inputs']['image'] == 'ref.png'
    assert reference['6']['inputs']['denoise'] == .72
