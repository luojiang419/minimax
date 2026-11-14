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
