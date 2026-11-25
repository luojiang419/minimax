import json
import base64
import io
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, asdict
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.cluster import ClusterRuntime, ClusterStore, ClusterUnavailable, build_view, install_cluster


@dataclass
class FakeJob:
    id: str
    status: str = 'running'
    output: str | None = None
    created_at: float = 1
    progress: int = 0


class FakeJobs:
    def __init__(self):
        self.data = {}
        self.calls = []
        self._comfy = SimpleNamespace(_is_ready=lambda: True)
        self._store = SimpleNamespace(save=lambda r: self.data.update({r['id']: SimpleNamespace(**r)}))

    def get(self, identifier):
        return self.data.get(identifier)

    def create(self, payload, request_id=None):
        self.calls.append(request_id)
        job = FakeJob(request_id)
        self.data[request_id] = job
        return job

    def cancel(self, identifier):
        job = self.data.get(identifier)
        if job:
            job.status = 'canceled'
        return job

    def list_active_jobs(self):
        return [asdict(j) for j in self.data.values() if j.status in {'queued', 'running'}]

    def page_works(self, **kwargs):
        return {'items': [], 'has_more': False}

    def list_job_history(self, **kwargs):
        return {'items': [], 'has_more': False}

    def completed_since(self, since):
        return 0


def config(identifier='A'):
    return {'enabled': True, 'node_id': identifier, 'role': 'coordinator' if identifier == 'A' else 'worker',
            'coordinator_id': 'A', 'secret': 'test-secret-' * 4,
            'nodes': [{'id': key, 'urls': [], 'public_url': f'https://{key.lower()}.example', 'gpu': key != 'A', 'slots': 1} for key in ('A', 'B', 'C')]}


@pytest.fixture
def cluster(tmp_path):
    nodes = {key: ClusterRuntime(tmp_path / key, FakeJobs(), config(key)) for key in ('A', 'B', 'C')}
    unavailable = set()

    def transport(node, method, path, data=None, timeout=12):
        if node in unavailable:
            raise ClusterUnavailable('offline')
        peer = nodes[node]
        if path.endswith('/health'):
            return peer.local_health()
        if path.endswith('/inventory'):
            return {'items': []}
        if path.endswith('/export'):
            return {'items': peer.export_records()}
        identifier = path.rsplit('/', 1)[-1]
        if '/execute/' in path:
            return peer.execute(identifier, data)
        if '/worker-cancel/' in path:
            return peer.worker_cancel(identifier)
        if '/job/' in path:
            return {'job': asdict(peer.jobs.get(identifier)) if peer.jobs.get(identifier) else None}
        raise AssertionError(path)

    for node in nodes.values():
        node._request = transport
    yield nodes, unavailable
    for node in nodes.values():
        node.stop()


def test_ten_jobs_use_two_gpu_nodes_and_keep_coordinator_idle(cluster):
    nodes, _ = cluster
    master = nodes['A']
    ids = [master.submit({'prompt': f'video {i}'})['id'] for i in range(10)]
    for _ in range(4):
        master.tick()
    assert sum(len(nodes[key].jobs.calls) for key in ('B', 'C')) == 2
    assert not nodes['A'].jobs.calls
    assert {r['node'] for r in master.store.rows() if r['node']} == {'B', 'C'}
    for _ in range(30):
        for key in ('B', 'C'):
            for job in nodes[key].jobs.data.values():
                job.status, job.output = 'done', '/outputs/' + job.id + '.mp4'
        master.tick()
        if all(j['status'] == 'done' for j in master.records()):
            break
    assert all(j['status'] == 'done' for j in master.records())
    assert sorted(nodes['B'].jobs.calls + nodes['C'].jobs.calls) == sorted(ids)


def test_simultaneous_idempotent_submission(tmp_path):
    store = ClusterStore(tmp_path / 'jobs.db')
    identifier = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=8) as pool:
        records = list(pool.map(lambda _: store.submit(identifier, {'prompt': 'same'}), range(16)))
    assert len(store.rows()) == 1
    assert len({r['created_at'] for r in records}) == 1
    with pytest.raises(ValueError, match='不同'):
        store.submit(identifier, {'prompt': 'different'})


def test_offline_assignment_is_retained_without_duplicate_migration(cluster):
    nodes, offline = cluster
    master = nodes['A']
    identifier = master.submit({'prompt': 'a video'})['id']
    assert master.store.assign(identifier, 'B')
    offline.add('B')
    master.tick()
    assert master.store.get(identifier)['node'] == 'B'
    assert not nodes['C'].jobs.calls
    assert master.get_record(identifier)['status'] == 'queued'
    offline.clear()
    master.tick()
    assert nodes['B'].jobs.calls == [identifier]


def test_worker_timeout_after_acceptance_is_not_reexecuted(cluster):
    nodes, _ = cluster
    master = nodes['A']
    identifier = master.submit({'prompt': 'once'})['id']
    master.store.assign(identifier, 'B')
    original = master._request
    raised = False
    def timeout_after_accept(node, method, path, data=None, timeout=12):
        nonlocal raised
        result = original(node, method, path, data, timeout)
        if '/execute/' in path and not raised:
            raised = True
            raise ClusterUnavailable('response lost')
        return result
    master._request = timeout_after_accept
    master.tick()
    master.tick()
    assert nodes['B'].jobs.calls == [identifier]


def test_restart_preserves_queued_and_assigned_jobs(cluster):
    nodes, _ = cluster
    master = nodes['A']
    identifier = master.submit({'prompt': 'persist'})['id']
    master.store.assign(identifier, 'B')
    reopened = ClusterStore(master.store.path)
    assert reopened.get(identifier)['node'] == 'B'
    assert json.loads(reopened.get(identifier)['record'])['status'] == 'queued'


def test_cancel_queued_never_executes(cluster):
    nodes, _ = cluster
    master = nodes['A']
    identifier = master.submit({'prompt': 'cancel'})['id']
    assert master.cancel(identifier)['status'] == 'canceled'
    master.tick()
    assert not nodes['B'].jobs.calls and not nodes['C'].jobs.calls


def test_cancel_running_reaches_original_worker(cluster):
    nodes, _ = cluster
    master = nodes['A']
    identifier = master.submit({'prompt': 'cancel'})['id']
    master.store.assign(identifier, 'B')
    master.tick()
    master.cancel(identifier)
    master.tick()
    assert nodes['B'].jobs.get(identifier).status == 'canceled'
    assert master.get_record(identifier)['status'] == 'canceled'


def test_worker_execution_deduplicates_parallel_delivery(cluster):
    nodes, _ = cluster
    worker = nodes['B']
    identifier = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: worker.execute(identifier, {'prompt': 'same'}), range(12)))
    assert worker.jobs.calls == [identifier]


def test_remote_media_and_references_preserve_origin(cluster):
    nodes, _ = cluster
    item = nodes['A'].present({'id': 'x', 'output': '/outputs/中文.mp4', 'reference_images': ['h3_refs/one.png'],
                               'upscale': {'status': 'done', 'output': '/outputs/中文-2x.mp4'}}, 'B')
    assert item['filename'] == 'cluster-B--中文.mp4'
    assert item['output'].startswith('/outputs/cluster-B--')
    assert item['reference_images'] == ['cluster-B--/h3_refs/one.png']
    assert item['upscale'] == {'status': 'done', 'output': '/outputs/cluster-B--%E4%B8%AD%E6%96%87-2x.mp4'}
    assert nodes['A'].media_target('B', '/outputs/a.mp4') == 'https://b.example/outputs/a.mp4'
    with pytest.raises(HTTPException):
        nodes['A'].media_target('B', '/outputs/../config/key')


def test_config_rejects_weak_secret_and_invalid_urls(tmp_path):
    cfg = config()
    cfg['secret'] = 'short'
    with pytest.raises(ValueError):
        ClusterRuntime(tmp_path, FakeJobs(), cfg)
    cfg = config()
    cfg['nodes'][0]['public_url'] = 'https://user:password@example.com'
    with pytest.raises(ValueError):
        ClusterRuntime(tmp_path, FakeJobs(), cfg)


def test_internal_endpoints_require_cluster_secret(tmp_path):
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/cluster.json').write_text(json.dumps(config()), encoding='utf-8')
    app = FastAPI()
    runtime = install_cluster(app, FakeJobs(), root=tmp_path, archive=None, prepare=None)
    with TestClient(app) as client:
        assert client.get('/api/cluster/internal/health').status_code == 401
        response = client.get('/api/cluster/internal/health', headers={'x-minimax-cluster-key': config()['secret']})
        assert response.status_code == 200
        assert response.json()['node_id'] == 'A'
        assert not response.json()['gpu']
        assert 'secret' not in client.get('/api/cluster/status').text
    runtime.stop()


def test_public_status_polling_and_download_route(tmp_path):
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/cluster.json').write_text(json.dumps(config()), encoding='utf-8')
    app = FastAPI()
    runtime = install_cluster(app, FakeJobs(), root=tmp_path, archive=None, prepare=None, service_uptime=lambda: 123.5)
    identifier = runtime.store.submit(str(uuid.uuid4()), {'prompt': 'test'})['id']
    runtime.store.assign(identifier, 'B')
    record = json.loads(runtime.store.get(identifier)['record'])
    runtime.store.update(identifier, dict(record, status='done', output='/outputs/test.mp4'))
    # 不启动协调线程：该用例只验证真实 ASGI 的读与媒体路由。
    with TestClient(app) as client:
        status = client.get('/api/status')
        assert status.status_code == 200
        assert status.json()['uptime_seconds'] == 123.5
        result = client.get('/api/jobs/' + identifier)
        assert result.status_code == 200
        assert result.json()['source_node'] == 'B'
        response = client.get('/api/jobs/' + identifier + '/download', follow_redirects=False)
        assert response.status_code == 307
        assert response.headers['location'] == 'https://b.example/outputs/test.mp4'
        response = client.get('/outputs/cluster-B--test.mp4', follow_redirects=False, headers={'Range': 'bytes=0-20'})
        assert response.status_code == 307
        assert response.headers['location'] == 'https://b.example/outputs/test.mp4'
        assert client.get('/api/works/page').json()['items'][0]['id'] == identifier
    runtime.stop()


def test_view_pagination_and_filters(cluster):
    nodes, _ = cluster
    master = nodes['A']
    for i in range(12):
        master.submit({'prompt': f'video {i}'})
    assert len(build_view(master, '/api/job-history', {'offset': '2', 'limit': '3'})['items']) == 3
    assert len(build_view(master, '/api/jobs', {})['items']) == 12
    assert not build_view(master, '/api/job-history', {'status': 'done'})['items']
    with pytest.raises(ValueError):
        build_view(master, '/api/job-history', {'limit': '1000'})


def test_optional_install_leaves_single_node_unchanged(tmp_path):
    app = FastAPI()
    assert install_cluster(app, FakeJobs(), root=tmp_path, archive=None, prepare=None) is None


def test_reference_idempotency_ignores_archive_uuid(tmp_path):
    store = ClusterStore(tmp_path / 'ref.db')
    identifier = str(uuid.uuid4())
    content = base64.b64encode(b'same image bytes').decode()
    a = store.submit(identifier, {'prompt': 'same', 'first_frame': {'filename': 'first-uuid-one.png', 'data': content}})
    b = store.submit(identifier, {'prompt': 'same', 'first_frame': {'filename': 'first-uuid-two.png', 'data': content}})
    assert a == b


def test_transport_uses_public_fallback_and_verifies_identity(cluster):
    nodes, _ = cluster
    master = nodes['A']
    master.nodes['B']['urls'] = ['http://private-b:7890', 'https://wrong-node.example']
    calls = []
    class Reply(io.BytesIO):
        pass
    class Opener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            if 'private-b' in request.full_url:
                raise OSError('network unreachable')
            if 'wrong-node' in request.full_url:
                return Reply(b'{"node_id":"C"}')
            return Reply(b'{"node_id":"B","ready":true}')
    master._opener = Opener()
    # 使用类实现，避免 fixture 的内存 transport 替代真实候选选择。
    result = ClusterRuntime._request(master, 'B', 'GET', '/api/cluster/internal/health')
    assert result['node_id'] == 'B'
    assert len(calls) == 3
    assert master._selected['B'][0] == 'https://b.example'
    calls.clear()
    ClusterRuntime._request(master, 'B', 'GET', '/api/cluster/internal/health')
    assert calls == ['https://b.example/api/cluster/internal/health']


def test_reference_pack_restricts_local_files_and_supports_virtual_paths(cluster, tmp_path, monkeypatch):
    from app import config as module
    nodes, _ = cluster
    master = nodes['A']
    monkeypatch.setattr(module, 'COMFY_INPUT_DIR', tmp_path / 'input')
    (tmp_path / 'input/h3_refs').mkdir(parents=True)
    (tmp_path / 'input/h3_refs/a.png').write_bytes(b'image')
    assert master.pack({'first_frame': 'h3_refs/a.png'})['first_frame']['data'] == base64.b64encode(b'image').decode()
    (tmp_path / 'secret.png').write_bytes(b'private')
    with pytest.raises(ValueError):
        master.pack({'first_frame': '../secret.png'})
    class Opener:
        def open(self, url, timeout):
            assert url == 'https://b.example/api/reference-input/h3_refs/original.png'
            return io.BytesIO(b'remote image')
    master._opener = Opener()
    packed = master.pack({'reference_images': ['cluster-B--/h3_refs/original.png']})
    assert base64.b64decode(packed['reference_images'][0]['data']) == b'remote image'


def test_no_gpu_startup_policy(tmp_path):
    from app.cluster_config import coordinator_only
    assert not coordinator_only(tmp_path)
    (tmp_path / 'config').mkdir()
    path = tmp_path / 'config/cluster.json'
    path.write_text(json.dumps(config()), encoding='utf-8')
    assert coordinator_only(tmp_path)
    path.write_text(json.dumps(config('B')), encoding='utf-8')
    assert not coordinator_only(tmp_path)


def test_cluster_cors_allows_source_download_from_other_workbench(tmp_path):
    from app.server import DesktopCors

    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/cluster.json').write_text(json.dumps(config('B')), encoding='utf-8')
    app = FastAPI()
    install_cluster(app, FakeJobs(), root=tmp_path, archive=None, prepare=None)
    origin = 'http://tauri.localhost'
    app.add_middleware(DesktopCors, allow_origins=[origin], allow_methods=['GET', 'POST', 'DELETE'], allow_headers=['*'])
    @app.get('/outputs/source.mp4')
    def source():
        return {'fixture': True}
    with TestClient(app) as client:
        preflight = client.options('/api/works/example', headers={
            'Origin': origin, 'Access-Control-Request-Method': 'DELETE',
        })
        assert preflight.status_code == 200
        assert preflight.headers['access-control-allow-origin'] == origin
        assert 'DELETE' in preflight.headers['access-control-allow-methods']
        rejected = client.options('/api/works/example', headers={
            'Origin': 'https://a.example', 'Access-Control-Request-Method': 'DELETE',
        })
        assert rejected.status_code == 400
        response = client.get('/outputs/source.mp4', headers={'Origin': 'https://a.example'})
        assert response.headers['access-control-allow-origin'] == 'https://a.example'
        assert 'Content-Range' in response.headers['access-control-expose-headers']
        response = client.get('/api/reference-input/cluster-C--/h3_refs/a.png', follow_redirects=False)
        assert response.headers['location'] == 'https://c.example/api/reference-input/h3_refs/a.png'


def test_coordinator_legacy_works_keep_their_source_on_worker_pages(cluster):
    nodes, _ = cluster
    master = nodes['A']
    master.jobs.page_works = lambda **kwargs: {'items': [{'id': 'legacy', 'output': '/outputs/old.mp4', 'filename': 'old.mp4', 'created_at': 1}], 'has_more': False}
    page = build_view(master, '/api/works/page', {})
    assert page['items'][0]['source_node'] == 'A'
    assert page['items'][0]['output'] == '/outputs/cluster-A--old.mp4'


def test_api_key_cannot_bypass_cluster_history_authentication(tmp_path):
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/cluster.json').write_text(json.dumps(config()), encoding='utf-8')
    app = FastAPI()
    def reject(request):
        raise HTTPException(401, 'invalid api key')
    studio = SimpleNamespace(keys=SimpleNamespace(principal=reject))
    runtime = install_cluster(app, FakeJobs(), root=tmp_path, archive=None, prepare=None, image_studio=studio)
    client = TestClient(app)
    assert client.get('/api/job-history', headers={'Authorization': 'Bearer invalid'}).status_code == 401
    runtime.stop()
