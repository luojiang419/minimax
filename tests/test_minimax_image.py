"""MiniMax图片家族参数与现有图片服务兼容合同。"""
import pytest
from fastapi import HTTPException
from app.image_studio import ImageStudio, ImageRequest, model_family, image_graph
from app.image_model_api import resolve_workflow
from app.minimax_image_workflow import MODEL, CLIP, VAE
from unittest.mock import Mock

import base64
import io
from PIL import Image


def reference_bytes(size, *, orientation=None):
    image = Image.new('RGB', size, '#d19952')
    # 两端不同颜色，用来确认缩放没有裁去边缘。
    image.paste('#ff0000', (0, 0, max(1, size[0] // 8), size[1]))
    image.paste('#0000ff', (size[0] * 7 // 8, 0, size[0], size[1]))
    out = io.BytesIO()
    exif = Image.Exif()
    if orientation: exif[274] = orientation
    image.save(out, format='PNG', exif=exif)
    return out.getvalue()


@pytest.mark.parametrize('size', [(6000, 4000), (4000, 6000), (4096, 4096), (8000, 2000), (10000, 2000), (128, 96)])
def test_minimax_reference_downscales_without_crop_or_upscale(size):
    from app.qwen_workflow import decode_reference
    raw = reference_bytes(size)
    prepared = decode_reference('data:image/png;base64,' + base64.b64encode(raw).decode(), max_short_edge=2048)
    with Image.open(io.BytesIO(prepared)) as image:
        assert min(image.size) <= 2048
        assert image.width * image.height <= 16_000_000
        assert image.width <= size[0] and image.height <= size[1]
        assert abs(image.width / image.height / (size[0] / size[1]) - 1) < .001
        assert image.getpixel((0, image.height // 2))[:3] == (255, 0, 0)
        assert image.getpixel((image.width - 1, image.height // 2))[:3] == (0, 0, 255)
        if min(size) <= 2048 and size[0] * size[1] <= 16_000_000:
            assert image.size == size


def test_minimax_reference_exif_and_invalid_input_limits():
    from app.qwen_workflow import png_bytes, decode_reference, MAX_UPLOAD_BYTES
    with Image.open(io.BytesIO(png_bytes(reference_bytes((6000, 4000), orientation=6), max_short_edge=2048))) as image:
        assert image.size == (2048, 3072)
        assert image.getexif().get(274, 1) == 1
    for raw, status in [(b'broken', 422), (b'x' * (MAX_UPLOAD_BYTES + 1), 413)]:
        with pytest.raises(HTTPException) as exc:
            png_bytes(raw, max_short_edge=2048)
        assert exc.value.status_code == status
    with pytest.raises(HTTPException) as exc:
        decode_reference('data:image/png;base64,invalid!', max_short_edge=2048)
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        png_bytes(reference_bytes((4096, 4096)))
    assert exc.value.status_code == 413  # 其他模型保留原有限制。


@pytest.mark.parametrize('multipart', [False, True], ids=['json', 'file-upload'])
def test_large_reference_uses_resolved_minimax_workflow_before_decoding(tmp_path, monkeypatch, multipart):
    import app.image_studio as mod
    import app.image_model_api as api
    from app.workflow_center import Center
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import time
    monkeypatch.setattr(mod, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(Center, 'check_family', lambda *args: None)
    monkeypatch.setattr(api, 'resolve_workflow', lambda *args: {
        'id':'test-minimax', 'name':'MiniMax', 'family':'minimax-image', 'settings':{}, 'steps':6, 'cfg':1,
    })
    studio = ImageStudio(Mock(), tmp_path / 'studio')
    try:
        studio.executor.shutdown(wait=True)
        studio.executor = Mock()
        def finish(_run, job, references, _settings):
            studio.save('jobs', {**job, 'status':'completed', 'finished_at':time.time()})
        studio.executor.submit.side_effect = finish
        raw = reference_bytes((6000, 4000))
        if multipart:
            monkeypatch.setattr(mod, 'ImageStudio', lambda _comfy: studio)
            app = FastAPI(); mod.install_routes(app, Mock())
            with TestClient(app) as client:
                response = client.post('/v1/images/edits', files={'image':('large.png', raw, 'image/png')},
                    data={'prompt':'保留画面', 'workflow_id':'test-minimax'})
                assert response.status_code == 200, response.text
        else:
            studio.create(ImageRequest(prompt='保留画面', workflow_id='test-minimax',
                image=['data:image/png;base64,' + base64.b64encode(raw).decode()]))
        # 请求的默认model仍为Qwen；必须以解析出的MiniMax工作流选择缩放策略。
        job, references = studio.executor.submit.call_args.args[1:3]
        assert job['model'] == 'minimax-image'
        with Image.open(io.BytesIO(references[0])) as image:
            assert image.size == (3072, 2048)
        assert (tmp_path / 'studio/references' / job['id'] / '0.png').read_bytes() == references[0]
    finally:
        studio.executor.shutdown(wait=True)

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
