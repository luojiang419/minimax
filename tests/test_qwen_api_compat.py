"""旧 Qwen 生图接口契约：任务、图库、蒙版、透明 PNG 与参考图打包。"""
import base64
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from unittest.mock import Mock

import app.image_studio as module
from app.image_processing import apply_mask
from app.image_studio import ImageRequest
from tests.test_image_studio import finished, png, studio as backend_studio

compat_studio = backend_studio


def data_url(raw):
    return 'data:image/png;base64,' + base64.b64encode(raw).decode()


def solid(color, size=(128, 96)):
    image = Image.new('RGB', size, color)
    output = io.BytesIO()
    image.save(output, format='PNG')
    return output.getvalue()


def test_legacy_paths_share_tasks_images_references_favorites_and_delete(compat_studio, monkeypatch):
    studio = compat_studio
    monkeypatch.setattr(module, 'ImageStudio', lambda _: studio)
    api = FastAPI()
    module.install_routes(api, Mock(_comfy=studio.comfy))
    with TestClient(api) as client:
        assert client.get('/qwen/health').json()['status'] == 'ok'
        assert client.get('/qwen/v1/models').json()['data'][0]['metadata']['reference_canvas']
        response = client.post('/qwen/api/jobs', json={'prompt': '旧接口兼容测试', 'n': 2, 'steps': 4, 'seed': 0,
                                                     'size': '512x512', 'image': [data_url(png())]})
        assert response.status_code == 202, response.text
        job = finished(studio, response.json()['id'])
        result = client.get('/qwen/api/jobs/' + job['id']).json()
        assert result['status'] == 'completed' and result['progress']['phase'] == 'completed'
        assert result['progress']['sample_step'] is None
        assert [item['batch_index'] for item in result['images']] == [1, 2]
        listed = client.get('/qwen/api/jobs').json()
        assert listed['jobs'][0]['id'] == job['id'] and listed['counts'] == {'queued': 0, 'running': 0}
        image_id = result['images'][0]['id']
        assert client.get(result['images'][0]['url'] + '?token=legacy').status_code == 200
        detail = client.get('/qwen/api/images/' + image_id).json()
        reference = Image.open(io.BytesIO(client.get(detail['references'][0]).content))
        assert reference.size == (128, 96) and reference.convert('RGB').getpixel((0, 0)) == (209, 153, 82)
        assert client.post('/qwen/api/images/' + image_id + '/favorite').json()['favorite']
        favorites = client.get('/qwen/api/images?favorite=true&q=旧接口').json()['images']
        assert [item['id'] for item in favorites] == [image_id]
        assert client.get('/qwen/api/images?q=没有的提示词').json()['images'] == []
        assert client.get('/qwen/api/images?key_id=old-key').json()['images'] == []
        assert client.delete('/qwen/api/images/' + image_id).status_code == 204
        remaining = client.get('/qwen/api/jobs/' + job['id']).json()['images']
        assert len(remaining) == 1 and remaining[0]['batch_index'] == 2
        assert len(client.get('/api/image-studio/images').json()['images']) == 1
        job.update(status='running', phase='sampling', sample_total=None, sample_step=None)
        studio.save('jobs', job)
        progress = client.get('/qwen/api/jobs/' + job['id']).json()['progress']
        assert progress['events_available'] is False and progress['sample_step'] is None
        assert client.get('/qwen/api/jobs').status_code == 200


@pytest.mark.parametrize('format', ['url', 'b64_json'])
def test_legacy_synchronous_results_are_downloadable_and_registered(compat_studio, monkeypatch, format):
    studio = compat_studio
    monkeypatch.setattr(module, 'ImageStudio', lambda _: studio)
    api = FastAPI()
    module.install_routes(api, Mock(_comfy=studio.comfy))
    with TestClient(api) as client:
        result = client.post('/qwen/v1/images/generations', json={
            'prompt': '兼容同步结果', 'size': '512x512', 'steps': 4, 'extra_body': {'response_format': format}})
        assert result.status_code == 200, result.text
        result = result.json()
        image = result['data'][0]
        raw = client.get(image['url']).content if format == 'url' else base64.b64decode(image['b64_json'])
        assert Image.open(io.BytesIO(raw)).size == (512, 512)
        assert len(client.get('/qwen/api/images').json()['images']) == 1


def test_twenty_references_are_preserved_and_packed_into_model_slots(compat_studio):
    studio = compat_studio
    references = [data_url(png()) for _ in range(20)]
    job = finished(studio, studio.create(ImageRequest(prompt='20 图兼容', image=references, size='512x512'))['id'])
    assert job['status'] == 'completed' and job['reference_count'] == 20
    assert len(job['references']) == 20
    graph = studio.execute.call_args.args[0]
    assert len([key for key in graph['4']['inputs'] if key.startswith('images.image_')]) == 16
    assert 'contact sheet' in graph['4']['inputs']['prompt']


def test_mask_api_keeps_black_regions_and_registers_original_inputs(compat_studio, monkeypatch):
    studio = compat_studio
    original, generated = solid('blue'), solid('red')
    mask = Image.new('L', (128, 96), 0)
    mask.paste(255, (64, 0, 128, 96))
    buffer = io.BytesIO()
    mask.save(buffer, format='PNG')
    studio.execute.return_value = generated
    monkeypatch.setattr(module, 'ImageStudio', lambda _: studio)
    api = FastAPI()
    module.install_routes(api, Mock(_comfy=studio.comfy))
    with TestClient(api) as client:
        response = client.post('/qwen/v1/images/edits', data={'prompt': '右侧变红', 'steps': 4, 'seed': 2, 'size': '512x512'},
                               files=[('image', ('original.png', original, 'image/png')),
                                      ('mask', ('mask.png', buffer.getvalue(), 'image/png'))])
        assert response.status_code == 200, response.text
        job = studio.get('jobs', response.json()['job_id'])
        image = Image.open(studio.image_path(job['images'][0]['id'])).convert('RGB')
        assert image.getpixel((20, 20)) == (0, 0, 255)
        assert image.getpixel((490, 20)) == (255, 0, 0)
        assert job['mask'] and job['images'][0]['masked'] and job['reference_count'] == 1
        graph = studio.execute.call_args.args[0]
        assert graph['4']['inputs']['resolution'] != 0
        assert len([key for key in graph['4']['inputs'] if key.startswith('images.image_')]) == 2
        assert client.post('/qwen/api/jobs', json={'prompt': '无参考的蒙版', 'mask': data_url(buffer.getvalue())}).status_code == 422
        assert client.post('/qwen/api/jobs', json={'prompt': '空蒙版', 'image': [data_url(original)], 'mask': data_url(solid('black'))}).status_code == 422
        assert client.get('/qwen/api/images/' + job['images'][0]['id'] + '/references/1').status_code == 404


def test_mask_composition_scales_to_the_requested_output():
    result = apply_mask(solid('blue'), solid('red'), solid('white'), 512, 768)
    image = Image.open(io.BytesIO(result))
    assert image.size == (512, 768) and image.getpixel((0, 0))[:3] == (255, 0, 0)


def test_api_accepts_full_seed_range_and_rejects_batch_overflow(compat_studio, monkeypatch):
    studio = compat_studio
    monkeypatch.setattr(module, 'ImageStudio', lambda _: studio)
    api = FastAPI()
    module.install_routes(api, Mock(_comfy=studio.comfy))
    with TestClient(api) as client:
        result = client.post('/qwen/v1/images/generations', json={
            'prompt': '最大种子', 'size': '512x512', 'steps': 1, 'seed': 2**63 - 1})
        assert result.status_code == 200
        job = studio.get('jobs', result.json()['job_id'])
        assert job['images'][0]['seed'] == 2**63 - 1
        assert client.post('/qwen/api/jobs', json={'prompt': '越界批量种子', 'seed': 2**63 - 1, 'n': 2}).status_code == 422
