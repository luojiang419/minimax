import copy
import time

import pytest
from fastapi import HTTPException

from app.cluster import build_view
from app.cluster_images import ClusterImages, normalize, public_job
from app.image_studio import ImageRequest
from app.qwen_keys import QwenPrincipal
from tests import test_cluster as cluster_tests


@pytest.fixture
def cluster(tmp_path):
    yield from cluster_tests.cluster.__wrapped__(tmp_path)


class Studio:
    def __init__(self):
        self.data = {}
        self.calls = []

    def list(self, table, **kwargs):
        return [copy.deepcopy(v) for v in self.data.values()] if table == 'jobs' else []

    def get(self, table, identifier):
        if identifier not in self.data:
            raise HTTPException(404, 'missing')
        return copy.deepcopy(self.data[identifier])

    def create(self, request, principal, *, request_id, local):
        self.calls.append(request_id)
        job = dict(id=request_id, status='running', created_at=time.time(), images=[],
                   key_id=principal.id, prompt=request.prompt)
        self.data[request_id] = job
        return copy.deepcopy(job)

    def save(self, table, job):
        self.data[job['id']] = copy.deepcopy(job)

    def cancel(self, identifier):
        self.data[identifier]['status'] = 'canceled'
        return self.get('jobs', identifier)


@pytest.fixture
def images(cluster):
    nodes, offline = cluster
    original = nodes['A']._request
    for runtime in nodes.values():
        studio = Studio()
        runtime.images = ClusterImages(runtime, studio)

    def transport(node, method, path, data=None, timeout=12):
        peer = nodes[node]
        identifier = path.rsplit('/', 1)[-1]
        if '/job/' in path:
            return {'job': peer.execution(identifier)}
        if '/image-cancel/' in path:
            return peer.images.cancel_local(identifier, data.get('record'))
        return original(node, method, path, data, timeout)

    for runtime in nodes.values():
        runtime._request = transport
    nodes['C'].nodes['C']['slots'] = 2
    return nodes


def test_images_fill_three_cards_and_fourth_uses_released_slot(images):
    origin = images['B']
    ids = [origin.images.create(ImageRequest(prompt=f'cube {i}'), QwenPrincipal())['id'] for i in range(4)]
    for _ in range(4):
        origin.tick()
    calls = {key: runtime.images.studio.calls for key, runtime in images.items()}
    assert len(calls['B']) == 1 and len(calls['C']) == 2 and not calls['A']
    waiting = next(i for i in ids if origin.store.get(i)['node'] is None)
    done = calls['C'][0]
    images['C'].images.studio.data[done].update(status='completed', finished_at=time.time())
    for _ in range(4):
        origin.tick()
    assert waiting in images['C'].images.studio.calls
    assert sum(len(n.images.studio.calls) for n in images.values()) == 4
    assert public_job(origin.get_record(done))['status'] == 'completed'
    assert not build_view(origin, '/api/jobs', {})['items']


def test_mixed_video_and_image_share_capacity_and_do_not_duplicate(images):
    origin = images['B']
    video = origin.submit({'prompt': 'video'})['id']
    image = origin.images.create(ImageRequest(prompt='image'), QwenPrincipal())['id']
    origin.store.assign(video, 'B')
    origin.store.assign(image, 'B')
    origin._sync_node('B')
    assert len(origin.active_executions()) == 1
    assert origin.store.get(image)['node'] is None
    for _ in range(3):
        origin.tick()
    node = origin.store.get(image)['node']
    assert node == 'C'
    payload = {'_cluster_kind': 'image'}
    assert images[node].execute(image, payload)['id'] == image
    assert images[node].images.studio.calls == [image]


def test_cancel_before_delivery_blocks_late_image_execute(images):
    origin = images['B']
    owner = QwenPrincipal('cancel-owner', 'owner', 'api')
    identifier = origin.images.create(ImageRequest(prompt='cancel'), owner)['id']
    row = origin.store.get(identifier)
    import json
    payload = json.loads(row['payload'])
    origin.store.assign(identifier, 'C')
    origin.cancel(identifier)
    origin._sync_node('C')
    assert images['C'].execute(identifier, payload)['status'] == 'canceled'
    assert not images['C'].images.studio.calls
    assert images['C'].execution(identifier)['key_id'] == owner.id


def test_private_reference_payload_not_exported_and_key_isolation(images):
    origin = images['B']
    owner = QwenPrincipal('owner', 'key', 'api')
    identifier = origin.images.create(ImageRequest(prompt='private'), owner)['id']
    record = origin.get_record(identifier)
    assert 'image_request' not in record and 'image_principal' not in record
    assert origin.images.job(identifier, owner)['id'] == identifier
    with pytest.raises(HTTPException) as exc:
        origin.images.job(identifier, QwenPrincipal('other', 'other', 'api'))
    assert exc.value.status_code == 404
    assert origin.images.list('jobs', QwenPrincipal('other', 'other', 'api')) == []
    import json
    queued = json.loads(origin.store.get(identifier)['payload'])
    assert 'model' not in queued['image_request']  # 保留“未指定模型，使用默认工作流”的原始语义。


def test_image_status_normalization_is_reversible():
    for state in ['queued', 'running', 'completed', 'failed', 'canceled']:
        assert public_job(normalize({'status': state}))['status'] == state


def test_old_video_only_peer_never_receives_image_payload(images):
    origin = images['B']
    identifier = origin.images.create(ImageRequest(prompt='image only'), QwenPrincipal())['id']
    images['C'].images = None
    for _ in range(2):
        origin._sync_node('C')
    assert origin.store.get(identifier)['node'] is None
    assert not images['C'].jobs.calls


def test_remote_gallery_preserves_image_dimensions_and_source(images):
    from types import SimpleNamespace
    runtime = images['B']
    runtime.image_studio = SimpleNamespace(work_items=lambda: [])
    runtime.federated_records = lambda: [{'id': 'remote-image-job', '_cluster_kind': 'image',
        'status': 'done', 'images': [{'id': 'remote-image', 'width': 512, 'height': 768,
            'created_at': 1, 'source_node': 'C', 'url': '/api/image-studio/images/remote-image/file'}]}]
    runtime.jobs.page_works = lambda **kw: {'items': kw.get('image_items', []), 'has_more': False}
    item = build_view(runtime, '/api/works/page', {'media_type': 'image'})['items'][0]
    assert item['resolution'] == '512x768' and item['has_metadata'] is True
    assert item['mode'] == '图片创作' and item['source_name'] == 'C'


def test_gpu_assignment_survives_persistent_history_and_restart(tmp_path):
    from app.job_store import JobStore
    from dataclasses import asdict
    from app.jobs import Job

    path = tmp_path / 'jobs.sqlite3'
    store = JobStore(path)
    store.save(asdict(Job(id='persistent-gpu', gpu_index='1', gpu_name='GPU test')))
    restored = JobStore(path)
    assert restored.get('persistent-gpu')['gpu_index'] == '1'
    assert restored.list()['items'][0]['gpu_name'] == 'GPU test'


def test_real_image_routes_keep_reference_file_and_internal_auth(tmp_path, monkeypatch):
    import base64
    from unittest.mock import Mock
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from app.cluster import ClusterRuntime
    from app.cluster_images import install
    import app.image_studio as module
    from tests import test_image_studio as studio_tests

    fixture = studio_tests.studio.__wrapped__(tmp_path, monkeypatch)
    studio = next(fixture)
    runtime = ClusterRuntime(tmp_path, cluster_tests.FakeJobs(), cluster_tests.config('B'))
    try:
        monkeypatch.setattr(module, 'ImageStudio', lambda _comfy: studio)
        identity = {'value': QwenPrincipal()}
        def principal(request: Request):
            return identity['value']
        studio.keys.principal = principal
        app = FastAPI()
        module.install_routes(app, Mock())
        install(app, runtime, studio)
        client = TestClient(app)
        reference = 'data:image/png;base64,' + base64.b64encode(studio_tests.png()).decode()
        response = client.post('/api/image-studio/jobs', json={'prompt': 'edit cube', 'image': [reference], 'size': '512x512', 'steps': 1})
        assert response.status_code == 202, response.text
        identifier = response.json()['id']
        import json
        payload = json.loads(runtime.store.get(identifier)['payload'])
        runtime.store.assign(identifier, 'B')
        runtime.execute(identifier, payload)
        assert studio_tests.finished(studio, identifier)['status'] == 'completed'
        runtime._sync_node('B')
        job = client.get('/api/image-studio/jobs/' + identifier).json()
        assert job['status'] == 'completed' and len(job['images']) == 1
        import io
        from PIL import Image
        restored = client.get(f'/api/image-studio/jobs/{identifier}/references/0')
        assert Image.open(io.BytesIO(restored.content)).convert('RGB').tobytes() == Image.open(io.BytesIO(studio_tests.png())).convert('RGB').tobytes()
        image_id = job['images'][0]['id']
        media = client.get(f'/api/image-studio/images/{image_id}/file')
        assert media.status_code == 200 and media.content.startswith(b'\x89PNG')
        denied = client.post('/api/cluster/internal/image-blob', json={'kind': 'image', 'id': image_id})
        assert denied.status_code == 401
        allowed = client.post('/api/cluster/internal/image-blob', json={'kind': 'image', 'id': image_id},
                              headers={'X-Minimax-Cluster-Key': runtime.secret})
        assert base64.b64decode(allowed.json()['data']) == media.content
        legacy = client.get('/qwen/api/jobs/' + identifier)
        assert legacy.status_code == 200 and legacy.json()['images'][0]['id'] == image_id
        assert client.get(f'/qwen/api/images/{image_id}/file').content == media.content
        assert client.post(f'/qwen/api/images/{image_id}/favorite').json()['favorite'] is True
        assert client.get('/qwen/api/images').json()['images'][0]['favorite'] is True
        assert client.get(f'/qwen/api/images/{image_id}/references/0').status_code == 200
        identity['value'] = QwenPrincipal('other', 'other', 'api')
        assert client.get(f'/api/image-studio/images/{image_id}/file').status_code == 404
        assert client.get(f'/qwen/api/images/{image_id}/file').status_code == 404
    finally:
        runtime.stop()
        try:
            next(fixture)
        except StopIteration:
            pass
