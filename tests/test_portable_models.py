import hashlib
import json
from unittest.mock import Mock

import pytest

from app import portable_models as module
from app import h3_models,comfy_client,qwen_node_profile,qwen_dependencies
from tests import test_h3_models as helpers


@pytest.fixture
def models(tmp_path,monkeypatch):
    yield from helpers.models.__wrapped__(tmp_path,monkeypatch)


def test_portable_h3_downloads_without_public_library_and_reuses_manual_files(models,monkeypatch):
    root,comfy,manifest,blobs,state=models
    monkeypatch.setenv('MINIMAX_PORTABLE_NODE','1')
    assert h3_models.prepare_models(root,comfy,helpers.graph())
    required=h3_models.required_models(helpers.graph(),manifest)
    assert {name for name,_ in state['requests']}==set(required)
    state['requests'].clear()
    assert not h3_models.prepare_models(root,comfy,helpers.graph())
    assert not state['requests']
    for name in required:assert (comfy/'models'/name).read_bytes()==blobs[name]


def test_portable_h3_backend_path_is_owned_and_prepared(tmp_path,monkeypatch):
    monkeypatch.setenv('MINIMAX_PORTABLE_NODE','1')
    monkeypatch.setattr(comfy_client,'ROOT_DIR',tmp_path)
    monkeypatch.setattr(comfy_client,'COMFY_DIR',tmp_path/'comfy')
    monkeypatch.setattr(comfy_client,'COMFY_HOST','127.0.0.1')
    prepare=Mock(return_value=False);monkeypatch.setattr(h3_models,'prepare_models',prepare)
    client=comfy_client.ComfyClient()
    try:
        client.prepare_h3_models(helpers.graph());prepare.assert_called_once()
    finally:client._startup_executor.shutdown()


def spec(data,url='https://modelscope.cn/models/test/fixture/resolve/master/weights.bin'):
    return {'size':len(data),'sha256':hashlib.sha256(data).hexdigest(),'urls':[url]}


def test_manual_model_has_priority_even_without_download_source(tmp_path,monkeypatch):
    root=tmp_path/'models';root.mkdir();target=root/'manual.safetensors';target.write_bytes(b'manual')
    fetch=Mock(side_effect=AssertionError('must stay offline'));monkeypatch.setattr(module,'download_verified',fetch)
    info=spec(b'manual');info['urls']=[]
    assert not module.prepare_models(tmp_path,root,{'manual.safetensors':info})
    fetch.assert_not_called();assert target.read_bytes()==b'manual'


def test_split_models_assemble_on_model_volume_and_verify_hash(tmp_path,monkeypatch):
    data=[b'first-part',b'second-part'];parts=[spec(value) for value in data]
    manifest=spec(b''.join(data));manifest.update(parts=parts,urls=[])
    seen=[]
    def download(urls,target,info,emit,canceled):
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data[len(seen)])
        seen.append(target);return target
    monkeypatch.setattr(module,'download_verified',download)
    models=tmp_path/'model-volume'
    assert module.prepare_models(tmp_path,models,{'diffusion_models/model.gguf':manifest})
    assert (models/'diffusion_models/model.gguf').read_bytes()==b''.join(data)
    assert all(path.is_relative_to(models) and not path.exists() for path in seen)


def test_untrusted_source_or_escaped_target_is_rejected(tmp_path):
    with pytest.raises(ValueError,match='魔塔'):
        module.prepare_models(tmp_path,tmp_path/'models',{'weights.bin':spec(b'abc','https://example.com/weights')})
    with pytest.raises(ValueError,match='路径非法'):
        module.prepare_models(tmp_path,tmp_path/'models',{'../outside':spec(b'abc')})


def test_empty_portable_gpu_defaults_to_downloadable_qwen_combination(tmp_path,monkeypatch):
    monkeypatch.setattr(qwen_node_profile,'PORTABLE',True)
    monkeypatch.setenv('MINIMAX_COMFY_DIR',str(tmp_path/'comfy'))
    for gpu in [{'name':'A100','memory_mib':81920,'compute_cap':'8.0'},
                {'name':'RTX 4080','memory_mib':32768,'compute_cap':'8.9'}]:
        assert qwen_node_profile.model_for_gpu(gpu)==qwen_node_profile.LEGACY_MODEL


def test_portable_qwen_uses_modelscope_preparer_for_custom_install_path(tmp_path,monkeypatch):
    monkeypatch.setenv('MINIMAX_PORTABLE_NODE','1')
    monkeypatch.setattr(qwen_node_profile,'MODEL',qwen_node_profile.LEGACY_MODEL)
    monkeypatch.setattr('app.external_models.load_settings',lambda _:{'qwen21':{}})
    scripts=tmp_path/'scripts';scripts.mkdir()
    weights=qwen_node_profile.portable_weights(qwen_node_profile.LEGACY_MODEL)
    specs={category+'/'+name:spec(b'weights') for category,name in weights.items()}
    (scripts/'qwen21-models.json').write_text(json.dumps({'models':specs}))
    prepare=Mock(return_value=True);monkeypatch.setattr(module,'prepare_models',prepare)
    assert qwen_dependencies.prepare_qwen_models(tmp_path,tmp_path/'comfy')
    assert prepare.call_args.args[1]==tmp_path/'comfy/models'


def test_portable_clone_prepares_only_requested_models(tmp_path,monkeypatch):
    from app.linux_native import prepare_managed_clone_models
    monkeypatch.setenv('MINIMAX_PORTABLE_NODE','1')
    prepare=Mock(return_value=True);monkeypatch.setattr(module,'prepare_models',prepare)
    prepare_managed_clone_models(tmp_path,tmp_path/'comfy',{'one.pth'},{'models':{'one.pth':spec(b'a'),'two.pth':spec(b'b')}},lambda *_:None,lambda:None)
    assert prepare.call_args.args[3]=={'one.pth'}


def test_manual_folder_is_recognized_by_workflow_center_without_network(tmp_path,monkeypatch):
    from app.workflow_center import Center
    monkeypatch.setenv('MINIMAX_PORTABLE_NODE','1')
    monkeypatch.setattr(qwen_node_profile,'MODEL',qwen_node_profile.LEGACY_MODEL)
    monkeypatch.setattr(qwen_node_profile,'CLIP','qwen3vl_8b_int8_convrot.safetensors')
    monkeypatch.setattr('app.external_models.load_settings',lambda _:{'qwen21':{}})
    scripts=tmp_path/'scripts';scripts.mkdir()
    source=helpers.ROOT/'scripts/workflow-model-catalog.json'
    (scripts/source.name).write_bytes(source.read_bytes())
    weights=qwen_node_profile.portable_weights(qwen_node_profile.LEGACY_MODEL)
    specs={category+'/'+name:spec(b'local weights') for category,name in weights.items()}
    (scripts/'qwen21-models.json').write_text(json.dumps({'models':specs}))
    comfy=tmp_path/'comfy';models=comfy/'models'
    center=Center(tmp_path,model_root=models)
    before=center.resources()
    assert all(not before[id]['ready'] and before[id]['downloadable'] for id in ['qwen','qwen-enc','qwen-vae'])
    for relative in specs:
        path=models/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'local weights')
    assert all(center.resources()[id]['ready'] for id in ['qwen','qwen-enc','qwen-vae'])
    fetch=Mock(side_effect=AssertionError('manual models must stay offline'));monkeypatch.setattr(module,'download_verified',fetch)
    assert not qwen_dependencies.prepare_qwen_models(tmp_path,comfy)
    fetch.assert_not_called()


def test_portable_image_preflight_does_not_download_windows_runtime(tmp_path,monkeypatch):
    from app import minimax_image_runtime
    monkeypatch.setenv('MINIMAX_PORTABLE_NODE','1')
    monkeypatch.setattr(comfy_client.ComfyClient,'_get_json',lambda *_args,**_kw:{})
    fetch=Mock(side_effect=AssertionError('unsupported backend must not download models'))
    monkeypatch.setattr(minimax_image_runtime,'download_verified',fetch)
    with pytest.raises(ValueError,match='Linux后端'):
        minimax_image_runtime.prepare_models(tmp_path)
    fetch.assert_not_called()
