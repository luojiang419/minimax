"""MiniMax图片家族参数与现有图片服务兼容合同。"""
import pytest
from fastapi import HTTPException
from app.image_studio import ImageStudio, ImageRequest, model_family, image_graph
from app.image_model_api import resolve_workflow
from app.minimax_image_workflow import MODEL, CLIP, VAE
from unittest.mock import Mock

def test_alias_and_native_reference_graph(tmp_path):
    for alias in ['minimax-image','MiniMax-H3-Image','minimaximg']:
        request=ImageRequest(model=alias,steps=6,prompt="a cup")
        assert model_family(alias)=='minimax-image'
        assert resolve_workflow(request,tmp_path,1) is None
    g=image_graph('minimax-image','Edit <Picture 1>. Change the cup to blue.',2048,2048,6,1,['ref.png'])
    assert g['4']['inputs']['images.image_1']==['21',0]
    assert g['6']['inputs']['latent_image']==['4',1]
    assert g['2']['inputs']['clip_name']==CLIP
    assert g['3']['inputs']['vae_name']==VAE

def test_service_rejects_invalid_parameters(tmp_path,monkeypatch):
    import app.image_studio as mod
    monkeypatch.setattr(mod,'ROOT_DIR',tmp_path)
    studio=ImageStudio(Mock(),tmp_path/'studio')
    try:
        for kwargs in [{'steps':20},{'cfg':4},{'advanced':{'main':{'cfg':3}}},{'sampler_name':'lcm'}]:
            with pytest.raises(HTTPException) as exc:
                studio.create(ImageRequest(model='minimax-image',prompt='a cup',**kwargs))
            assert exc.value.status_code==422
    finally:studio.executor.shutdown(wait=True)


def test_registered_workflow_resolves_existing_local_weights():
    from pathlib import Path
    from app.workflow_center import Center
    center=Center(Path(__file__).resolve().parents[1])
    catalog=center.catalog()
    preset=next(w for w in catalog['presets'] if w['id']=='minimax-image-default')
    assert preset['family']=='MiniMaxImage'
    assert preset['steps']==6 and preset['cfg']==1
    assert preset['max_references']==16
    assert preset['encoder']=='minimax-image-encoder'
