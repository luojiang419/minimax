"""原版编辑器的真实接口、作品合成与图片用户隔离。"""
import io
import time
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from PIL import Image

import app.image_studio as module
from app.atlas_workbench import PREFIX
from app.qwen_keys import QwenPrincipal
from tests.test_image_studio import studio

SOURCE_ID = 'a' * 32


def make_app(studio, monkeypatch):
    monkeypatch.setattr('app.image_prompt_optimizer.available', lambda: False)
    image = Image.new('RGB', (800, 600), '#587d69')
    image.save(studio.directory / f'{SOURCE_ID}.png')
    studio.save('images', {'id': SOURCE_ID, 'prompt': '原图', 'width': 800, 'height': 600,
                          'created_at': 1, 'url': f'/api/image-studio/images/{SOURCE_ID}/file'})
    monkeypatch.setattr(module, 'ImageStudio', lambda _: studio)
    monkeypatch.setenv('MINIMAX_IMAGE_STUDIO_DIR', str(studio.directory))
    app = FastAPI()
    module.install_routes(app, Mock())
    from app.browser_assets import asset_prefix
    app.mount(asset_prefix(module.WEB_DIR), StaticFiles(directory=str(module.WEB_DIR)))
    return app


def wait_job(client, url):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        response = client.get(url)
        assert response.status_code == 200, response.text
        value = response.json()
        if value['status'] not in {'queued', 'running'}:
            assert value['status'] == 'succeeded', value
            return value
        time.sleep(.03)
    raise AssertionError('原版编辑任务超时')


@pytest.mark.parametrize('model', ['minimax-image', 'qwen-image-2.1'])
def test_upstream_edit_generate_layers_versions_and_gallery(studio, monkeypatch, model):
    app = make_app(studio, monkeypatch)
    generated = []

    def create(request, principal):
        generated.append((request, principal))
        identifier = 'b' * 32
        Image.new('RGB', tuple(map(int, request.size.split('x'))), '#c13f56').save(studio.directory / f'{identifier}.png')
        studio.save('images', {'id': identifier, 'atlas_internal': True})
        return {'id': 'c' * 32, 'status': 'completed', 'images': [{'id': identifier}]}

    monkeypatch.setattr(studio, 'create', create)
    with TestClient(app) as client:
        response = client.post(PREFIX + '/sources/' + SOURCE_ID)
        assert response.status_code == 200, response.text
        document = response.json()
        assert document['slots'] == []
        assert client.post(PREFIX + '/sources/' + SOURCE_ID).json()['document_id'] == document['document_id']
        identifier = document['document_id']
        base = PREFIX + '/documents/' + identifier
        document['slots'] = [{'slot_id': 'SLOT_01', 'name': '手工标定', 'bbox': [80, 90, 220, 190]}]
        saved = client.put(base, json=document)
        assert saved.status_code == 200, saved.text
        draft = client.put(base + '/local/drafts/SLOT_01', json={
            'prompt': '只把此处衣服改为红色', 'provider_id': 'minimax', 'model': model,
            'target': 'region', 'feather': 0, 'expected_revision': 0,
        })
        assert draft.status_code == 200, draft.text
        mask = client.post(base + '/local/masks', json={'slot_id': 'SLOT_01', 'draft_revision': draft.json()['revision']})
        assert mask.status_code == 200, mask.text
        mask = wait_job(client, base + '/local/masks/' + mask.json()['id'])
        candidate = client.post(base + '/local/candidates', json={'slot_id': 'SLOT_01',
            'draft_revision': draft.json()['revision'], 'mask_id': mask['id'], 'auto_apply': True})
        assert candidate.status_code == 200, candidate.text
        candidate = wait_job(client, base + '/local/candidates/' + candidate.json()['id'])
        state = client.get(base + '/local').json()
        assert state['active'] == {'SLOT_01': candidate['id']}
        image_response = client.get(state['output_url'])
        assert image_response.status_code == 200
        result = Image.open(io.BytesIO(image_response.content)).convert('RGB')
        assert result.size == (800, 600)
        assert result.getpixel((10, 10)) == (88, 125, 105)
        assert result.getpixel((160, 160)) == (193, 63, 86)
        work = client.post(base + '/save-work').json()
        assert work['id'] == SOURCE_ID
        assert work['created_at'] == 1
        assert len(client.get('/api/image-studio/images').json()['images']) == 1
        assert len(client.get('/api/image-studio/jobs').json()['jobs']) == 1
        assert studio.get('images', work['id'])['atlas_document_id'] == identifier
        assert client.get(work['url']).status_code == 200
        assert client.post(PREFIX + '/sources/' + work['id']).json()['document_id'] == identifier
        assert all(not item.get('atlas_internal') for item in studio.list('images'))
        request, principal = generated[0]
        assert request.model == model and len(request.image) == 1
        assert ('<Picture 1>' in request.prompt) == (model == 'minimax-image')
        assert '<image1>' not in request.prompt  # Qwen 单图不加编号。
        assert not any(token in request.prompt for token in ['SLOT_', '粉色轮廓', 'bbox_in_input_canvas'])
        assert principal.role == 'admin'
        hidden = client.put(base + '/local/layers', json={'expected_revision': state['revision'], 'layers': [
            {'slot_id': 'SLOT_01', 'visible': False, 'opacity': 100, 'mask_kind': 'candidate'}]})
        assert hidden.status_code == 200, hidden.text
        undone = client.post(base + '/local/history/undo', json={'expected_revision': hidden.json()['revision']})
        assert undone.status_code == 200, undone.text
        assert client.get(PREFIX + '/history/settings').json()['retention'] == 'forever'
        assert len(client.get(base + '/local').json()['candidates']) == 1
        latest = client.post(base + '/save-work').json()
        assert latest['id'] == work['id'] and latest['job_id'] == work['job_id']
        assert latest['url'] != work['url']
        assert len(client.get('/api/image-studio/images').json()['images']) == 1
        reverted = client.post(base + '/local/revert/SLOT_01', json={'expected_revision': undone.json()['revision']})
        assert reverted.status_code == 200, reverted.text
        restored = client.post(base + '/save-work').json()
        assert restored['id'] == SOURCE_ID
        assert Image.open(io.BytesIO(client.get(restored['url']).content)).convert('RGB').getpixel((160, 160)) == (88, 125, 105)
        assert len(client.get('/api/image-studio/images').json()['images']) == 1


@pytest.mark.parametrize('model', ['minimax-image', 'qwen-image-2.1'])
@pytest.mark.parametrize('target', ['region', 'auto', 'mixed'])
def test_batch_generation_uses_frozen_clean_edits(studio, monkeypatch, model, target):
    app = make_app(studio, monkeypatch)
    captured = []

    def create(request, principal):
        captured.append(request)
        import uuid
        identifier = uuid.uuid4().hex
        Image.new('RGB', tuple(map(int, request.size.split('x'))), '#cb4161').save(studio.directory / f'{identifier}.png')
        studio.save('images', {'id': identifier, 'atlas_internal': True})
        return {'id': 'c' * 32, 'status': 'completed', 'images': [{'id': identifier}]}

    monkeypatch.setattr(studio, 'create', create)
    with TestClient(app) as client:
        doc = client.post(PREFIX + '/sources/' + SOURCE_ID).json()
        base = PREFIX + '/documents/' + doc['document_id']
        doc['slots'] = [{'slot_id': 'SLOT_01', 'name': '衣服', 'bbox': [100, 100, 250, 200]},
                        {'slot_id': 'SLOT_02', 'name': '鞋子', 'bbox': [120, 310, 200, 150]}]
        if target == 'mixed':
            doc['slots'].append({'slot_id': 'SLOT_03', 'name': '大衣', 'bbox': [500, 100, 200, 350]})
        doc['reviewed'] = True
        assert client.put(base, json=doc).status_code == 200
        requirements = {'SLOT_01': '只把衣服改为红色', 'SLOT_02': '只把鞋子改为黑色'}
        if target == 'mixed':
            requirements['SLOT_03'] = '换成及膝大衣'
        for sid, prompt in requirements.items():
            assert client.put(base + '/local/drafts/' + sid, json={
                'prompt': prompt, 'provider_id': 'minimax', 'model': model, 'target': 'auto' if target == 'mixed' else target,
                'feather': 0, 'expected_revision': 0}).status_code == 200
        current_doc = client.get(base).json()
        response = client.post(PREFIX + '/jobs/prepare', json={
            'document_id': doc['document_id'], 'version': current_doc['version'], 'mode': 'quick',
            'bindings': {sid: [] for sid in requirements}, 'provider_id': 'minimax', 'model': model})
        assert response.status_code == 200, response.text
        groups = response.json()['groups']
        assert all('reconstruction_envelopes' not in group for group in groups if 'SLOT_03' not in group['slot_ids'])
        if target == 'mixed':
            assert any('reconstruction_envelopes' in group for group in groups if 'SLOT_03' in group['slot_ids'])
        identifier = response.json()['job_id']
        assert client.post(PREFIX + '/jobs/' + identifier + '/run').status_code == 200
        wait_job(client, PREFIX + '/jobs/' + identifier)
        assert len(captured) == len(groups) and all(len(request.image) == 1 for request in captured)
        prompt = ' '.join(request.prompt for request in captured)
        assert all(text in prompt for text in requirements.values())
        assert 'SLOT_' not in prompt and 'bbox_in_input_canvas' not in prompt


def test_atlas_records_and_artifacts_are_scoped_to_image_key(studio, monkeypatch):
    app = make_app(studio, monkeypatch)
    principal = {'value': QwenPrincipal(id='user-a', role='api')}
    monkeypatch.setattr(studio.keys, 'principal', lambda request: principal['value'])
    source = studio.get('images', SOURCE_ID); source['key_id'] = 'user-a'; studio.save('images', source)
    with TestClient(app) as client:
        response = client.post(PREFIX + '/sources/' + SOURCE_ID)
        assert response.status_code == 200, response.text
        document = response.json()
        principal['value'] = QwenPrincipal(id='user-b', role='api')
        assert client.post(PREFIX + '/sources/' + SOURCE_ID).status_code == 404
        assert client.get(PREFIX + '/documents/' + document['document_id']).status_code == 404
        assert client.get(document['base_url']).status_code == 404
        assert client.get(PREFIX + '/history/tasks').json()['tasks'] == []


def test_release_guard_accepts_upstream_geometry_and_rejects_missing_resize(tmp_path, monkeypatch):
    from pathlib import Path
    import shutil
    import scripts.installer.release_features as release
    root = Path(__file__).resolve().parents[1]
    feature = 'local-image-edit-resize-and-focus'
    for relative in set(release.FEATURE_FILES) | {'web/studio/workflow-center.js'}:
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / relative, destination)
    monkeypatch.setattr(release, 'FEATURES', {feature: release.FEATURES[feature]})
    assert feature in release.validate_features(tmp_path)
    path = tmp_path / 'web/image-studio/atlas/index.html'
    path.write_text(path.read_text(encoding='utf-8').replace('function moveHotspot(', 'function removedMove('), encoding='utf-8')
    with pytest.raises(ValueError, match='累计功能回退'):
        release.validate_features(tmp_path)


def test_installer_payload_includes_the_complete_upstream_package():
    from pathlib import Path
    from scripts.installer.release_features import payload_snapshot
    root = Path(__file__).resolve().parents[1]
    payload = payload_snapshot(root)
    package = root / 'app/atlas_upstream'
    required = [p.relative_to(root).as_posix() for p in package.rglob('*')
                if p.is_file() and '__pycache__' not in p.parts]
    assert required and all(name in payload for name in required)
    assert not any('__pycache__' in name or name.endswith('.pyc') for name in payload)


def test_saved_work_replaces_original_card_and_consolidates_legacy_steps(studio, monkeypatch):
    from app.atlas_workbench import AtlasWorkbench, CONTEXT
    from app.atlas_upstream import edit_jobs, local_edits
    from app.atlas_upstream.submission import write_json
    import shutil

    app = make_app(studio, monkeypatch)
    original = studio.get('images', SOURCE_ID)
    studio.save('images', {**original, 'favorite': True})
    with TestClient(app) as client:
        doc = client.post(PREFIX + '/sources/' + SOURCE_ID).json()
        identifier = doc['document_id']
        bridge = AtlasWorkbench(studio)
        token = CONTEXT.set({'bridge': bridge, 'principal': QwenPrincipal()})
        try:
            folder = local_edits.root(identifier)
            folder.mkdir(parents=True, exist_ok=True)
            Image.new('RGB', (800, 600), '#cb4161').save(folder / 'composite-1.png')
            state = {'active': {'SLOT_01': 'candidate'}, 'revision': 1, 'drafts': {'SLOT_01': {'prompt': '衣服改红'}}}
            first = bridge.save_work(identifier, state)
            known = edit_jobs.read(folder / 'minimax-works.json')
            for image_id, job_id in [('d' * 32, '4' * 32), ('e' * 32, '5' * 32)]:
                item = {**first, 'id': image_id, 'job_id': job_id, 'filename': image_id + '.png',
                        'url': '/api/image-studio/images/' + image_id + '/file'}
                shutil.copyfile(folder / 'composite-1.png', studio.directory / item['filename'])
                studio.save('images', item)
                studio.save('jobs', {'id': job_id, 'status': 'completed', 'images': [item], 'created_at': 2})
                known['old-' + image_id] = image_id
            write_json(folder / 'minimax-works.json', known)
            assert len(studio.list('images')) == 3
            Image.new('RGB', (800, 600), '#224a9c').save(folder / 'composite-2.png')
            second = bridge.save_work(identifier, {**state, 'revision': 2})
            assert first['id'] == second['id'] == SOURCE_ID
            assert first['job_id'] == second['job_id']
            assert second['favorite'] is True and second['created_at'] == 1
            assert len(studio.list('images')) == len(studio.list('jobs')) == 1
            assert first['url'] != second['url']
            for image_id in ('d' * 32, 'e' * 32):
                assert (studio.directory / (image_id + '.png')).is_file()
                assert studio.get('images', image_id)['atlas_internal'] is True
            assert Image.open(local_edits.source_path(identifier)).convert('RGB').getpixel((50, 50)) == (88, 125, 105)
            assert client.post(PREFIX + '/sources/' + SOURCE_ID).json()['document_id'] == identifier
        finally:
            CONTEXT.reset(token)
