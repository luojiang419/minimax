"""外部权重识别、只读复用与工作流契约；合成张量仅用于元数据测试，不进行推理。"""
import copy
import importlib.util
import json
import struct
import sys
import types
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import external_models as external
from app.krea_workflow import comfy_prompt as krea_prompt
from app.qwen_workflow import comfy_prompt as qwen_prompt


def weight(path, keys=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = keys or {'test.weight': [1]}
    header = {key: {'dtype': 'F32', 'shape': shape, 'data_offsets': [index * 4, index * 4 + 4]}
              for index, (key, shape) in enumerate(keys.items())}
    data = json.dumps(header).encode()
    path.write_bytes(struct.pack('<Q', len(data)) + data + b'\0' * (len(keys) * 4))
    return path


def assets(root, family='krea2'):
    names = {'krea2': ['krea2_turbo_fp8_scaled.safetensors', 'qwen3vl_4b_fp8_scaled.safetensors', 'qwen_image_vae.safetensors'],
             'qwen21': ['qwen_image_2.1_bf16.safetensors', 'qwen3vl_8b_bf16.safetensors', 'qwen_image_2.1_vae_bf16.safetensors']}
    return {role: weight(root / category / 'nested' / name) for role, category, name in
            zip(['model', 'clip', 'vae'], ['diffusion_models', 'text_encoders', 'vae'], names[family])}


def settings(path=''):
    return {'path': str(path), 'components': {}, 'lora_path': '', 'loras': []}


def configured(tmp_path, family='krea2'):
    files = assets(tmp_path / 'library/models', family)
    result = external.save_family(family, settings(tmp_path / 'library'), tmp_path)
    return files, result['settings']


def test_recursive_upper_directory_and_exact_file_find_sibling_components(tmp_path):
    files = assets(tmp_path / 'parent/many/deep/levels/models')
    before = {p: p.read_bytes() for p in files.values()}
    for selected in [tmp_path, files['model']]:
        found = external.inspect_family('krea2', settings(selected), tmp_path)
        assert found['ready'], found
        assert found['settings']['components'] == {role: str(path) for role, path in files.items()}
    assert all(path.read_bytes() == raw for path, raw in before.items())


def test_empty_missing_and_truncated_paths_are_explicit(tmp_path):
    root = tmp_path / 'empty'
    root.mkdir()
    for selected in [root, root / 'missing']:
        found = external.inspect_family('krea2', settings(selected), tmp_path)
        assert not found['ready'] and found['message'] == '未发现模型'
    (root / 'krea2_turbo.safetensors').write_bytes(b'not a weight')
    found = external.inspect_family('krea2', settings(root), tmp_path)
    assert found['message'] == '未发现模型' and found['warnings']


def test_duplicate_candidates_require_confirmation_and_explicit_file_wins(tmp_path):
    files = assets(tmp_path / 'models')
    weight(tmp_path / 'models/diffusion_models/other/krea2_turbo_bf16.safetensors')
    found = external.inspect_family('krea2', settings(tmp_path), tmp_path)
    assert found['ambiguous'] == ['model'] and not found['ready']
    with pytest.raises(ValueError, match='多个模型候选'):
        external.save_family('krea2', settings(tmp_path), tmp_path)
    selected = external.save_family('krea2', settings(files['model']), tmp_path)
    assert selected['ready']


def test_tensor_structure_identifies_renamed_main_and_rejects_wrong_family(tmp_path):
    file = weight(tmp_path / 'renamed.safetensors', {'txtfusion.projector.weight': [1]})
    assert external.identify(file, 'krea2') == ['model']
    assert external.identify(file, 'qwen21') == []
    qwen = weight(tmp_path / 'renamed-qwen.safetensors', {'txt_in.text_norm.weight': [1], 'transformer_blocks.0.attn.norm_q.weight': [1]})
    assert external.identify(qwen, 'qwen21') == ['model']
    clip = weight(tmp_path / 'encoder.safetensors', {'model.embed_tokens.weight': [151936, 2560]})
    assert external.identify(clip, 'krea2') == ['clip']
    assert external.identify(clip, 'qwen21') == []


def test_qwen21_vae_and_h3_loras_are_not_krea_components(tmp_path):
    vae = weight(tmp_path / 'qwen_image_2.1_vae_bf16.safetensors')
    lora = weight(tmp_path / 'h3_lora.safetensors', {'blocks.0.lora_A.weight': [1]})
    assert external.identify(vae, 'krea2') == []
    assert external.identify(lora, 'krea2') == []
    assert external.identify(lora, 'qwen21') == []


def test_renamed_vae_uses_architecture_and_cannot_cross_model_families(tmp_path):
    qwen = weight(tmp_path / 'renamed.safetensors', {
        'decoder.upsamples.0.upsamples.0.residual.2.weight': [1], 'decoder.head.2.weight': [4, 1, 1, 3, 3]})
    assert external.identify(qwen, 'qwen21') == ['vae']
    assert external.identify(qwen, 'krea2') == []
    audio = weight(tmp_path / 'audio.safetensors', {'pre_block.attn.zero_k_bias': [1]})
    assert external.identify(audio, 'h3') == ['audio_vae']


def test_h3_submission_rewrites_external_models_after_acceleration_validation(tmp_path, monkeypatch):
    from app import comfy_client
    file = weight(tmp_path / 'minimax_h3_fl2va.safetensors')
    external.save_family('h3', {'path': str(file), 'components': {}, 'loras': []}, tmp_path)
    monkeypatch.setattr(comfy_client, 'ROOT_DIR', tmp_path)
    client = comfy_client.ComfyClient()
    client.ensure_running = Mock()
    client.prepare_external_backend = Mock()
    client._ensure_generation_budget = Mock()
    client.check_h3_nodes = Mock(return_value={'ok': True})
    client._post_json = Mock(side_effect=RuntimeError('captured'))
    graph = {'1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'minimax_h3_fl2va.safetensors', 'weight_dtype': 'default'}}}
    try:
        with pytest.raises(RuntimeError, match='captured'):
            client.run_prompt(graph)
        payload = json.loads(client._post_json.call_args.args[1])['prompt']
        assert payload['1']['inputs']['unet_name'].startswith('external/')
        assert graph['1']['inputs']['unet_name'] == 'minimax_h3_fl2va.safetensors'
        client.prepare_external_backend.assert_called_once()
    finally:
        client._startup_executor.shutdown()


def test_h3_identifies_both_variants_and_mode_only_requires_used_components(tmp_path):
    names = {'model': 'minimax_h3_fl2va_bf16', 'ref_model': 'minimax_h3_ref2va_int8',
             'clip': 'qwen3vl_32b_minimax_h3_int8', 'vae': 'minimax_h3_video_vae_fp16',
             'audio_vae': 'minimax_h3_audio_vae_fp32', 'turbo': 'minimax_h3_fl2v_turbo_lora'}
    for name in names.values():
        weight(tmp_path / 'weights/deep' / (name + '.safetensors'))
    result = external.save_family('h3', settings(tmp_path / 'weights'), tmp_path)
    assert result['ready'] and set(result['settings']['components']) == set(names)
    graph = {'1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'minimax_h3_ref2va_int8.safetensors'}},
             '2': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'minimax_h3_audio_vae_fp32.safetensors'}}}
    external.apply_models(graph, 'h3', tmp_path)
    assert 'ref2va' in graph['1']['inputs']['unet_name']
    assert 'audio' in graph['2']['inputs']['vae_name']
    result['settings']['components'].pop('model')
    external.apply_models(copy.deepcopy(graph), 'h3', tmp_path, settings=result['settings'])


@pytest.mark.parametrize('family', ['krea2', 'qwen21'])
def test_model_lora_chain_uses_original_files_and_native_loader(tmp_path, family):
    files, config = configured(tmp_path, family)
    lora = weight(tmp_path / 'custom/Art.safetensors', {'transformer.lora_A.weight': [1]})
    second = weight(tmp_path / 'custom/Other.safetensors', {'transformer.lora_A.weight': [1]})
    config['loras'] = [{'path': str(lora), 'strength': .65}, {'path': str(second), 'strength': .25}]
    config['lora_path'] = str(lora)
    result = external.save_family(family, config, tmp_path)
    graph = (krea_prompt if family == 'krea2' else qwen_prompt)('测试', 512, 512, 8, 5, [])
    external.apply_models(graph, family, tmp_path, settings=result['settings'])
    assert graph['1']['class_type'] == 'UNETLoader'
    assert graph['900']['inputs']['strength_model'] == .65
    assert graph['901']['inputs']['model'] == ['900', 0]
    assert graph['901']['inputs']['strength_model'] == .25
    assert graph['9' if family == 'qwen21' else '6']['inputs']['model'] == ['901', 0]
    registry = json.loads((tmp_path / 'outputs/runtime/external-model-registry.json').read_text(encoding='utf-8'))
    assert registry['diffusion_models'][graph['1']['inputs']['unet_name']] == str(files['model'])
    assert not (tmp_path / 'vendor').exists()
    assert external.load_settings(tmp_path)[family]['loras'][0]['strength'] == .65


def test_gguf_switches_loader_and_never_uses_safetensors_options(tmp_path):
    _, config = configured(tmp_path, 'qwen21')
    gguf = tmp_path / 'qwen-image-2.1-UC-Q6_K.gguf'
    gguf.write_bytes(b'GGUF' + struct.pack('<IQQ', 3, 1, 0) + b'\0' * 128)
    config['components']['model'] = str(gguf)
    graph = external.apply_models(qwen_prompt('x', 512, 512, 8, 1, []), 'qwen21', tmp_path, settings=config)
    assert graph['1']['class_type'] == 'UnetLoaderGGUF'
    assert 'weight_dtype' not in graph['1']['inputs']


def test_missing_weights_fail_without_network_and_preserve_other_families(tmp_path):
    files, config = configured(tmp_path)
    configured(tmp_path, 'qwen21')
    assert external.load_settings(tmp_path)['krea2'] == config
    files['clip'].unlink()
    with pytest.raises(ValueError, match='文本编码器'):
        external.apply_models(krea_prompt('x', 512, 512, 8, 1, []), 'krea2', tmp_path)
    with pytest.raises(ValueError, match='未发现模型'):
        external.apply_models(krea_prompt('x', 512, 512, 8, 1, []), 'krea2', tmp_path, settings=settings())


def test_krea_reference_requires_style_lora_and_preserves_sampling_chain(tmp_path):
    _, config = configured(tmp_path)
    graph = krea_prompt('x', 512, 512, 8, 1, ['1.png', '2.png'])
    with pytest.raises(ValueError, match='style_reference'):
        external.apply_models(copy.deepcopy(graph), 'krea2', tmp_path, settings=config)
    style = weight(tmp_path / 'krea2_style_reference.safetensors', {'transformer.lora_A.weight': [1]})
    config['components']['style'] = str(style)
    applied = external.apply_models(graph, 'krea2', tmp_path, settings=config)
    assert applied['6']['inputs']['model'] == ['12', 0]
    assert applied['12']['inputs']['model'] == ['899', 0]
    assert applied['4']['inputs']['image2'] == ['22', 0]
    assert applied['6']['inputs']['positive'] == ['11', 0]


def test_bridge_updates_live_and_keeps_submitted_aliases(tmp_path, monkeypatch):
    weight1 = weight(tmp_path / 'old.safetensors')
    alias1 = external.alias_path('diffusion_models', str(weight1), tmp_path)
    fake = types.ModuleType('folder_paths')
    fake.get_filename_list = lambda category: ['built-in.safetensors']
    fake.get_full_path = lambda category, name: 'built-in-path'
    monkeypatch.setitem(sys.modules, 'folder_paths', fake)
    monkeypatch.setenv('MINIMAX_PROJECT_ROOT', str(tmp_path))
    spec = importlib.util.spec_from_file_location('external_bridge_test', Path(__file__).resolve().parents[1] / 'comfy_extensions/minimax_external_models/__init__.py')
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    assert alias1 in fake.get_filename_list('unet')
    assert fake.get_full_path('unet', alias1) == str(weight1)
    weight2 = weight(tmp_path / 'other/old.safetensors')
    alias2 = external.alias_path('diffusion_models', str(weight2), tmp_path)
    assert alias1 != alias2
    assert {alias1, alias2} <= set(fake.get_filename_list('diffusion_models'))
    assert fake.get_full_path('vae', alias1) is None
    weight1.unlink()
    assert fake.get_full_path('unet', alias1) is None


def test_external_qwen_does_not_download_even_if_components_missing(tmp_path, monkeypatch):
    from app import qwen_dependencies
    external.save_family('qwen21', settings(tmp_path / 'not-found'), tmp_path)
    download = Mock(side_effect=AssertionError('不得联网下载'))
    monkeypatch.setattr(qwen_dependencies, 'download_verified', download)
    assert qwen_dependencies.prepare_qwen_models(tmp_path, tmp_path / 'vendor/ComfyUI') is False
    download.assert_not_called()


def test_h3_partial_encoder_and_multiple_loras_feed_real_model_chain(tmp_path):
    from app.h3_workflow import build_prompt, sanitize_request
    clip = weight(tmp_path / 'qwen3vl_32b_minimax_h3_int8.safetensors')
    loras = [weight(tmp_path / f'h3_art_{i}.safetensors', {'diffusion_model.blocks.0.attn.qkv_proj.lora_A.weight': [1]}) for i in range(2)]
    setting = {'components': {'clip':str(clip)}, 'loras':[{'path':str(p),'strength':v} for p,v in zip(loras,[.7,.25])]}
    external.save_family('h3',setting,tmp_path)
    graph = build_prompt(sanitize_request({'prompt':'Ocean','duration':1}),acceleration_mode='standard',nsfw_enabled=False)
    external.apply_models(graph,'h3',tmp_path)
    assert graph['6']['inputs']['unet_name'].startswith('minimax_h3_')
    assert all(n['inputs']['clip_name'].startswith('external/') for n in graph.values() if n.get('class_type')=='CLIPLoader')
    custom = [n for key,n in graph.items() if key.startswith('external_lora_')]
    assert [n['inputs']['strength_model'] for n in custom] == [.7,.25]
    assert custom[0]['inputs']['model'] == ['6',0]
    assert custom[1]['inputs']['model'] == ['external_lora_6_0',0]
    assert any(n.get('inputs',{}).get('model') == ['external_lora_6_1',0] for n in graph.values())


def test_external_h3_settings_cannot_replace_vsa_model_or_add_lora(tmp_path):
    from app.h3_workflow import build_prompt, sanitize_request
    from app.h3_vsa import VSA_MODEL, validate_prompt
    base = weight(tmp_path / 'minimax_h3_fl2va.safetensors')
    graph = build_prompt(sanitize_request({'prompt':'Ocean','duration':1}),acceleration_mode='vsa_4step',nsfw_enabled=False)
    external.apply_models(graph,'h3',tmp_path,settings={'components':{'model':str(base)}})
    assert graph['6']['inputs']['unet_name'] == VSA_MODEL
    validate_prompt(graph)
    with pytest.raises(ValueError,match='VSA.*LoRA'):
        external.apply_models(graph,'h3',tmp_path,settings={'loras':[{'path':str(base),'strength':1}]})


def test_h3_jobs_capture_settings_before_queue_execution(tmp_path,monkeypatch):
    import threading
    from app import jobs
    lora = weight(tmp_path / 'h3_art.safetensors',{'block.lora_A.weight':[1]})
    external.save_family('h3',{'loras':[{'path':str(lora),'strength':.8}]},tmp_path)
    monkeypatch.setattr(jobs,'ROOT_DIR',tmp_path)
    monkeypatch.setattr(jobs,'gpu_memory_total_gb',lambda:24)
    monkeypatch.setattr(jobs,'acceleration_mode',lambda:'standard')
    monkeypatch.setattr(jobs,'nsfw_enabled',lambda:False)
    monkeypatch.setattr(jobs,'reserve_video',Mock())
    manager=jobs.JobManager.__new__(jobs.JobManager)
    manager._comfy=Mock();manager._comfy.startup_status.return_value={}
    manager._store=Mock();manager._lock=threading.Lock();manager._jobs={};manager._job_order={};manager._next_order=0;manager._executor=Mock()
    first=manager.create({'prompt':'Ocean','duration':1})
    external.save_family('h3',{},tmp_path)
    second=manager.create({'prompt':'Ocean','duration':1})
    assert first.external_models['loras'][0]['strength']==.8
    assert second.external_models['loras']==[]


def test_model_preparation_persists_percentage_and_clears_on_terminal_status(tmp_path):
    import threading
    from app.jobs import Job,JobManager
    manager=JobManager.__new__(JobManager);manager._lock=threading.Lock();manager._store=Mock();manager._jobs={'test':Job(id='test',status='running')}
    manager._model_progress('test','FastH3 VSA',37,'VSA 模型下载 · 37/100 MB')
    assert manager._jobs['test'].model_preparation['phase']=='download'
    assert manager._store.save.call_args[0][0]['model_preparation']['percent']==37
    manager._model_progress('test','FastH3 VSA',65,'正在验证SHA-256')
    assert manager._jobs['test'].model_preparation['phase']=='verify'
    manager._update('test',status='error')
    assert manager._jobs['test'].model_preparation is None


def test_h3_explicit_missing_directory_cannot_silently_use_defaults(tmp_path):
    setting={'path':str(tmp_path/'missing'),'components':{},'loras':[]}
    with pytest.raises(ValueError,match='H3 未发现'):
        external.save_family('h3',setting,tmp_path)
    with pytest.raises(ValueError,match='H3 未发现'):
        external.apply_models({},'h3',tmp_path,settings=setting)


def test_model_library_directory_discovers_supported_families_without_saving(tmp_path):
    library=tmp_path/'model'
    krea=assets(library,'krea2');qwen=assets(library,'qwen21')
    h3=weight(library/'diffusion_models/nested/minimax_h3_fl2va_int8.safetensors')
    weight(library/'other/unknown.safetensors')
    result=external.command('scan_external_model_directory',{'path':str(library)},tmp_path)
    found={m['family']:m for m in result['models']}
    assert set(found)=={'h3','qwen21','krea2'}
    assert found['krea2']['settings']['components']['model']==str(krea['model'])
    assert found['qwen21']['settings']['components']['model']==str(qwen['model'])
    assert found['h3']['settings']['components']['model']==str(h3)
    assert not (tmp_path/'config/external-models.json').exists()
    assert external.inspect_family('krea2',settings(krea['model']))['ready']


def test_model_library_retains_multiple_candidates_and_rejects_missing_directory(tmp_path):
    library=tmp_path/'models';assets(library,'krea2')
    weight(library/'nested/krea2_turbo_bf16.safetensors')
    result=external.inspect_directory(str(library),tmp_path)
    model=next(m for m in result['models'] if m['family']=='krea2')
    assert model['ambiguous']==['model']
    assert 'model' not in model['settings']['components']
    assert len(model['candidates']['model'])==2
    with pytest.raises(ValueError,match='存在的模型目录'):
        external.inspect_directory(str(tmp_path/'missing'),tmp_path)


def test_imported_candidates_from_multiple_folders_remain_selectable(tmp_path):
    one=weight(tmp_path/'a/minimax_h3_fl2va_int8.safetensors')
    two=weight(tmp_path/'b/minimax_h3_fl2va_fp8.safetensors')
    clip=weight(tmp_path/'text/qwen3vl_32b_minimax_h3_int8.safetensors')
    configs=external.defaults()
    first=external.import_model_paths({'paths':[str(one)],'family':'h3','role':'model','settings':configs},tmp_path)['models'][0]
    configs['h3']=first['settings']
    second=external.import_model_paths({'paths':[str(two),str(clip)],'family':'h3','settings':configs},tmp_path)['models'][0]
    assert {c['path'] for c in second['candidates']['model']}=={str(one),str(two)}
    assert second['settings']['components']['model']==str(one)
    selected={**second['settings'],'components':{**second['settings']['components'],'model':str(two)}}
    saved=external.save_family('h3',selected,tmp_path)
    assert saved['settings']['components']['model']==str(two)
    assert saved['settings']['components']['clip']==str(clip)
    assert len(external.inspect_family('h3',root=tmp_path)['candidates']['model'])==2


def test_h3_explicit_default_can_be_combined_with_external_components(tmp_path):
    clip=weight(tmp_path/'qwen3vl_32b_minimax_h3_int8.safetensors')
    base=weight(tmp_path/'minimax_h3_fl2va_int8.safetensors')
    result=external.save_family('h3',{'path':str(tmp_path),'sources':[str(base)],'components':{'clip':str(clip)},'default_roles':['model']},tmp_path)
    assert 'model' not in result['settings']['components']
    assert result['settings']['components']['clip']==str(clip)
    assert 'model' not in result['ambiguous']


def test_browser_file_drop_resolves_registered_original_by_header_and_size(tmp_path):
    import hashlib
    lora=weight(tmp_path/'weights/Art.safetensors',{'blocks.0.lora_A.weight':[1]})
    external.inspect_directory(str(lora.parent),tmp_path)
    info={'name':lora.name,'size':lora.stat().st_size,'header_sha256':hashlib.sha256(lora.read_bytes()[:65536]).hexdigest()}
    found=external.import_model_paths({'files':[info],'family':'h3','role':'lora','settings':external.defaults()},tmp_path)
    assert found['models'][0]['settings']['loras']==[{'path':str(lora),'strength':1}]
    assert not found['unresolved']
    unknown=external.import_model_paths({'files':[{**info,'header_sha256':'0'*64}],'family':'h3','role':'lora'},tmp_path)
    assert unknown['models']==[] and unknown['unresolved']==[lora.name]
    assert '模型库目录' in unknown['message']
    assert not (tmp_path/'config/external-models.json').exists()


def test_component_drop_rejects_wrong_architecture_and_missing_paths(tmp_path):
    wrong=weight(tmp_path/'qwen3vl_4b_fp8.safetensors')
    with pytest.raises(ValueError,match='兼容'):
        external.import_model_paths({'paths':[str(wrong)],'family':'h3','role':'clip'},tmp_path)
    with pytest.raises(ValueError,match='引用路径不存在'):
        external.import_model_paths({'paths':[str(tmp_path/'lost.safetensors')]},tmp_path)


def test_saved_library_candidates_are_listed_again_after_reload(tmp_path):
    one=weight(tmp_path/'models/diffusion_models/minimax_h3_fl2va_int8.safetensors')
    two=weight(tmp_path/'models/diffusion_models/minimax_h3_fl2va_fp8.safetensors')
    external.save_family('h3',{'path':str(tmp_path/'models'),'components':{'model':str(one)}},tmp_path)
    result=external.command('get_external_models',{},tmp_path)
    h3=next(m for m in result['models'] if m['family']=='h3')
    assert {i['path'] for i in h3['candidates']['model']}=={str(one),str(two)}


def test_reset_all_external_models_clears_sources_and_loras_and_restores_default_graphs(tmp_path):
    from app import browser_settings
    from app.h3_workflow import build_prompt, sanitize_request
    _, config = configured(tmp_path, 'qwen21')
    configured(tmp_path, 'krea2')
    lora = weight(tmp_path / 'Art.safetensors', {'transformer.lora_A.weight': [1]})
    external.save_family('h3', {'loras': [{'path': str(lora), 'strength': .7}],
                              'sources': [str(lora)], 'default_roles': ['model']}, tmp_path)
    original = qwen_prompt('test', 512, 512, 8, 1, [])
    submitted = external.apply_models(copy.deepcopy(original), 'qwen21', tmp_path, settings=config)
    registry = (tmp_path / 'outputs/runtime/external-model-registry.json').read_bytes()
    # 真实浏览器命令分发与桌面使用同一重置入口。
    result = browser_settings.execute('reset_external_models', {}, tmp_path)
    assert external.load_settings(tmp_path) == external.defaults()
    assert {model['family']: model['settings'] for model in result['models']} == external.defaults()
    assert all(not any(model['candidates'].values()) for model in result['models'])
    assert external.apply_models(copy.deepcopy(original), 'qwen21', tmp_path) == original
    h3 = build_prompt(sanitize_request({'prompt': 'Ocean', 'duration': 1}), acceleration_mode='standard', nsfw_enabled=False)
    assert external.apply_models(copy.deepcopy(h3), 'h3', tmp_path) == h3
    assert submitted['1']['inputs']['unet_name'].startswith('external/')
    assert (tmp_path / 'outputs/runtime/external-model-registry.json').read_bytes() == registry
    assert lora.is_file()
    # 重复点击及原配置损坏时也能恢复，无需读取旧权重。
    (tmp_path / 'config/external-models.json').write_text('broken', encoding='utf-8')
    external.command('reset_external_models', {}, tmp_path)
    assert external.load_settings(tmp_path) == external.defaults()
