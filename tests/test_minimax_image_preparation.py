"""覆盖未安装编码器、选择后准备、重复选择与完整依赖清单。"""
import json,threading,time
from pathlib import Path
from unittest.mock import patch
from app.minimax_image_runtime import Preparation,prepare_models

def test_fresh_install_prepares_all_three_models_and_reuses_encoder(tmp_path):
    models={'diffusion_models/image.safetensors':{'size':1,'urls':['https://modelscope.cn/image'],'sha256':'a'*64},'text_encoders/encoder.safetensors':{'size':1,'urls':['https://modelscope.cn/encoder'],'sha256':'b'*64},'vae/image.safetensors':{'size':1,'urls':['https://modelscope.cn/vae'],'sha256':'c'*64}}
    (tmp_path/'scripts').mkdir();(tmp_path/'scripts/minimax-image-models.json').write_text(json.dumps({'models':models}))
    encoder=tmp_path/'vendor/ComfyUI/models/text_encoders/encoder.safetensors';encoder.parent.mkdir(parents=True);encoder.write_bytes(b'e')
    downloaded=[]
    def download(urls,target,spec,emit):
        if not target.exists():target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(b'x');downloaded.append(target)
    with patch('app.minimax_image_runtime.download_verified',download):prepare_models(tmp_path)
    assert len(downloaded)==2
    assert encoder.read_bytes()==b'e'
    assert all((tmp_path/'vendor/ComfyUI/models'/name).exists() for name in models)

def test_selection_starts_one_background_worker(tmp_path):
    started=threading.Event();finish=threading.Event();calls=[]
    def models(root,emit):calls.append(root);started.set();finish.wait(3)
    p=Preparation(tmp_path)
    assert p.status()['state']=='idle'
    with patch('app.minimax_image_runtime.prepare_models',models),patch('app.minimax_image_dependencies.cached'),patch('app.minimax_image_dependencies.cache_base'):
        assert p.start()['state']=='preparing';assert started.wait(1)
        assert p.start()['state']=='preparing';assert len(calls)==1
        finish.set();p.worker.join(3)
    assert p.status()['state']=='ready'

def test_dependency_manifest_describes_full_cumulative_snapshot():
    from app.minimax_image_dependencies import load
    root=Path(__file__).resolve().parents[1];data=load(root)
    base=json.loads((root/'scripts/h3-dependencies.json').read_text())
    assert set(base['backend']['files'])<=set(data['complete_backend_files'])
    assert data['complete_node_files']==base['nodes']['files']
    assert data['archive']['size']<1024*1024


def test_cold_backend_installs_without_attempting_to_stop_a_nonexistent_process():
    from app.comfy_client import ComfyClient
    from unittest.mock import Mock
    client=ComfyClient();client._prepare_dependencies=Mock();client._stop_exclusive_local_backend=Mock()
    with patch('app.minimax_image_dependencies.installed',return_value=False),patch('app.minimax_image_dependencies.install') as install,patch('app.comfy_client._is_tcp_port_in_use',return_value=False):
        client.prepare_minimax_image_backend()
    install.assert_called_once();client._stop_exclusive_local_backend.assert_not_called()


def test_unowned_backend_is_never_overwritten():
    import pytest
    from app.comfy_client import ComfyClient,ComfyError
    from unittest.mock import Mock
    client=ComfyClient();client._prepare_dependencies=Mock();client._get_json=Mock(return_value={'queue_running':[],'queue_pending':[]});client._stop_exclusive_local_backend=Mock(side_effect=ComfyError('unowned'))
    with patch('app.minimax_image_dependencies.installed',return_value=False),patch('app.minimax_image_dependencies.install') as install,patch('app.comfy_client._is_tcp_port_in_use',return_value=True):
        with pytest.raises(ComfyError):client.prepare_minimax_image_backend()
    install.assert_not_called()
