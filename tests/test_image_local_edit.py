"""多选区经过正式图片任务保存，兼容模型与作品隔离。"""
import base64
import io
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import app.image_studio as module
from app.image_local_edit import LocalEditRequest, selection_guide
from app.qwen_keys import QwenPrincipal
from tests.test_image_studio import finished, studio


SOURCE_ID = 'a' * 32
SIZE = (320, 256)


def encode(image):
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def seed_source(studio):
    source = Image.new('RGBA', SIZE, (17, 28, 51, 128))
    source.save(studio.directory / f'{SOURCE_ID}.png')
    studio.save('images', {'id': SOURCE_ID, 'width': SIZE[0], 'height': SIZE[1], 'key_id': 'owner',
                           'transparent': True, 'url': f'/api/image-studio/images/{SOURCE_ID}/file'})
    return source


def mask(bounds):
    image = Image.new('L', SIZE)
    ImageDraw.Draw(image).rectangle(bounds, fill=255)
    return encode(image)


@pytest.mark.parametrize(('model', 'references', 'attachments'), [
    (None, 2, 4),
    ('qwen-image-2.1', 1, 3),
    ('zimage', 0, 1),
])
def test_local_edit_models_composite_and_save(studio, monkeypatch, model, references, attachments):
    source = seed_source(studio)
    monkeypatch.setenv('MINIMAX_IMAGE_STUDIO_DIR', str(studio.directory))
    monkeypatch.setattr(module, 'ImageStudio', lambda _comfy: studio)
    real_graph = module.image_graph
    graph_calls = []

    def graph(family, prompt, width, height, steps, seed, names, **kwargs):
        value = real_graph(family, prompt, width, height, steps, seed, names, **kwargs)
        if prompt != 'probe':
            graph_calls.append((family, prompt, len(names), steps))
        return value

    classes = studio.comfy._get_json.return_value
    for family in ('minimax-image', 'zimage'):
        for node in real_graph(family, 'probe', 512, 512, 6, 1, []).values():
            required = classes.setdefault(node['class_type'], {}).setdefault('input', {}).setdefault('required', {})
            for field in ('unet_name', 'clip_name', 'vae_name'):
                if field in node['inputs']:
                    required.setdefault(field, [[]])[0].append(node['inputs'][field])
    monkeypatch.setattr(module, 'image_graph', graph)
    monkeypatch.setattr('app.minimax_image_runtime.prepare_models', Mock())
    app = FastAPI()
    module.install_routes(app, Mock())

    refs = [encode(Image.new('RGB', (64, 64), color)) for color in ('red', 'white')][:references]
    body = {'source_image_id': SOURCE_ID, 'regions': [
        {'prompt': '修改左侧', 'mask': mask((25, 30, 80, 90)), 'references': refs},
        {'prompt': '修改右侧', 'mask': mask((180, 130, 255, 220)), 'feather': 8},
    ]}
    if model:
        body['model'] = model
    with TestClient(app) as client:
        submitted = client.post('/api/image-studio/local-edits', json=body)
        assert submitted.status_code == 202, submitted.text
        job = finished(studio, submitted.json()['id'])
        assert job['status'] == 'completed', job
        item, = job['images']
        assert job['model'] == (model or 'minimax-image')
        assert job['generation_mode'] == '局部编辑'
        assert job['local_edit_current'] == 2
        assert job['local_edit']['regions'][0]['reference_count'] == references
        if model is None:
            assert job['steps'] == 6
        assert [('修改左侧' in prompt, count, steps) for _, prompt, count, steps in graph_calls] == [
            (True, attachments, job['steps']), (False, attachments-references, job['steps']),
        ]
        assert '修改右侧' in graph_calls[1][1]
        with Image.open(io.BytesIO(client.get(item['url']).content)) as result:
            assert result.size == SIZE
            assert result.getchannel('A').tobytes() == source.getchannel('A').tobytes()
            for y in range(SIZE[1]):
                for x in range(SIZE[0]):
                    if 25 <= x <= 80 and 30 <= y <= 90 or 180 <= x <= 255 and 130 <= y <= 220:
                        continue
                    assert result.getpixel((x, y)) == source.getpixel((x, y))
            assert result.getpixel((50, 50)) != source.getpixel((50, 50))
            assert result.getpixel((210, 175)) != source.getpixel((210, 175))
        assert any(work['id'] == item['id'] and work['mode'] == '局部编辑' for work in studio.work_items())


def test_rejects_invisible_image_and_incompatible_region(studio):
    seed_source(studio)
    model = 'qwen-image-2.1'
    reference = encode(Image.new('RGB', (64, 64)))
    request = LocalEditRequest(source_image_id=SOURCE_ID, model=model,
                               regions=[{'prompt': '修改', 'mask': mask((0, 0, 20, 20)), 'references': [reference, reference]}])
    with pytest.raises(module.HTTPException) as invisible:
        studio.create_local_edit(request, QwenPrincipal(id='other', role='api'))
    assert invisible.value.status_code == 404
    with pytest.raises(module.HTTPException, match='最多 1 张') as invalid:
        studio.create_local_edit(request, QwenPrincipal(id='owner', role='api'))
    assert invalid.value.status_code == 422
    assert not studio.list('jobs')


def test_selection_guide_marks_outline_without_covering_background():
    source = Image.new('RGBA', (96, 96), '#32ac76')
    selected = Image.new('L', source.size)
    ImageDraw.Draw(selected).rectangle((32, 32, 64, 64), fill=255)
    with Image.open(io.BytesIO(selection_guide(source, selected, source.size))) as guide:
        assert guide.getpixel((48, 48)) == source.getpixel((48, 48))
        assert guide.getpixel((10, 10)) == source.getpixel((10, 10))
        assert guide.getpixel((31, 48)) == (243, 39, 129, 255)


def test_layer_visibility_order_and_versions_survive_new_requests(studio, monkeypatch):
    source = seed_source(studio)
    monkeypatch.setenv('MINIMAX_IMAGE_STUDIO_DIR', str(studio.directory))
    monkeypatch.setattr(module, 'ImageStudio', lambda _comfy: studio)
    patches = [(200, 20, 40), (20, 80, 200)]
    output = []
    for color in patches:
        stream = io.BytesIO()
        Image.new('RGB', (128,96), color).save(stream, format='PNG')
        output.append(stream.getvalue())
    studio.execute.side_effect = output
    app = FastAPI()
    module.install_routes(app, Mock())
    payload = {'source_image_id':SOURCE_ID, 'model':'qwen-image-2.1', 'regions':[
        {'prompt':'底层', 'mask':mask((40,40,185,180)), 'feather':0},
        {'prompt':'上层', 'mask':mask((100,100,260,230)), 'feather':0},
    ]}
    with TestClient(app) as client:
        request = client.post('/api/image-studio/local-edits', json=payload)
        assert request.status_code == 202, request.text
        job = finished(studio, request.json()['id'])
        assert job['status'] == 'completed', job
        version, = job['images']
        assert version['local_edit']['root_image_id'] == SOURCE_ID
        assert all(region['box'] for region in version['local_edit']['regions'])
        route = f"/api/image-studio/images/{version['id']}/local-edit-composite"

        blank = client.post(route, json={'layers':[]})
        assert blank.status_code == 200
        with Image.open(io.BytesIO(blank.content)) as result:
            assert result.tobytes() == source.tobytes()
        layers = [{'index':1}, {'index':0,'opacity':50}]
        preview = client.post(route, json={'layers':layers})
        assert preview.status_code == 200
        with Image.open(io.BytesIO(preview.content)) as result:
            assert result.getpixel((145,145)) == (110,50,120,128)
            assert result.getpixel((10,10)) == source.getpixel((10,10))
        saved = client.post(route, json={'layers':layers,'save':True})
        assert saved.status_code == 200, saved.text
        item = saved.json()
        assert item['id'] != version['id']
        assert item['local_edit']['parent_version_id'] == version['id']
        assert client.get(item['url']).content == preview.content
        records = client.get(f"/api/image-studio/images/{item['id']}/local-edit-versions").json()
        assert records['root_image_id'] == SOURCE_ID
        assert {record['id'] for record in records['versions']} == {SOURCE_ID,version['id'],item['id']}
        assert any(work['id'] == item['id'] for work in studio.work_items())
        assert studio.execute.call_count == 2
