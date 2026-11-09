import copy
import json
import time

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.cluster import ClusterRuntime, ClusterCors
from app.cluster_management import ClusterDirectory, install_management, public_address
from tests.test_cluster import FakeJobs, config


@pytest.fixture
def directory(tmp_path):
    runtime = ClusterRuntime(tmp_path, FakeJobs(), config())
    directory = ClusterDirectory(runtime)
    yield directory
    runtime.stop()


def test_bulk_addresses_are_deduplicated_and_numbered_persistently(directory):
    result = directory.change('add', {'addresses': ['https://one.example/', 'https://two.example', 'https://ONE.example']})
    assert [r['code'] for r in result['items']][-2:] == ['S004', 'S005']
    cfg = json.loads((directory.runtime.root / 'config/cluster.json').read_text())
    reopened = ClusterRuntime(directory.runtime.root, FakeJobs(), cfg)
    try:
        other = ClusterDirectory(reopened)
        assert other.change('add', {'addresses': ['https://three.example']})['items'][-1]['code'] == 'S006'
    finally:
        reopened.stop()


def test_edit_preserves_code_and_immediately_updates_works_label(directory):
    directory.change('edit', {'id': 'B', 'name': '渲染二号', 'public_url': 'https://b.example'})
    work = directory.runtime.present({'id': 'job', 'output': '/outputs/file.mp4'}, 'B')
    assert work['source_name'] == '渲染二号' and work['source_code'] == 'S002'


def test_delete_keeps_media_origin_and_does_not_reuse_number(directory):
    directory.change('delete', {'id': 'B'})
    assert 'B' not in {r['id'] for r in directory.rows()['items']}
    assert directory.runtime.media_target('B', '/outputs/old.mp4') == 'https://b.example/outputs/old.mp4'
    result = directory.change('add', {'addresses': ['https://new.example']})
    assert result['items'][-1]['code'] == 'S004'
    assert not directory.runtime.nodes['B']['enabled']


def test_active_worker_and_coordinator_cannot_be_deleted(directory):
    with pytest.raises(HTTPException):
        directory.change('delete', {'id': 'A'})
    job = directory.runtime.store.submit('job', {'prompt': 'test'})
    directory.runtime.store.assign(job['id'], 'B')
    with pytest.raises(HTTPException):
        directory.change('delete', {'id': 'B'})


@pytest.mark.parametrize('address', ['https://host/path', 'https://user:pass@host', 'file:///tmp/a', 'https://host:abc', 'https://host?token=x'])
def test_invalid_address_rejects_entire_batch_atomically(directory, address):
    before = copy.deepcopy(directory.runtime.config)
    with pytest.raises(ValueError):
        directory.change('add', {'addresses': ['https://valid.example', address]})
    assert before == directory.runtime.config


def test_online_and_generated_count_and_secret_are_correct(directory):
    directory.runtime.health['B'] = {'online': True, 'checked_at': time.time(), 'generated_count': 12}
    result = directory.rows()
    row = next(r for r in result['items'] if r['id'] == 'B')
    assert row['online'] and row['generated_count'] == 12
    assert directory.runtime.secret not in json.dumps(result)
    directory.runtime.health['B']['checked_at'] -= 60
    assert not next(r for r in directory.rows()['items'] if r['id'] == 'B')['online']


def test_image_clone_receives_new_identity_and_new_directory(directory, tmp_path):
    worker = ClusterRuntime(tmp_path / 'clone', FakeJobs(), config('B'))
    clone = ClusterDirectory(worker)
    try:
        directory.change('add', {'addresses': ['https://clone.example']})
        identifier = directory.rows()['items'][-1]['id']
        def raw(node, path, payload=None):
            if path.endswith('/health'):
                return worker.local_health()
            return clone.enroll(payload)
        directory._raw = raw
        directory.provision(identifier)
        assert worker.node_id == identifier and worker.coordinator
        assert not directory.runtime.nodes[identifier]['pending']
        assert worker.nodes[identifier]['code'] == 'S004'
    finally:
        worker.stop()


def test_routes_enforce_management_access_and_internal_secret(tmp_path):
    app = FastAPI()
    runtime = ClusterRuntime(tmp_path, FakeJobs(), config())
    install_management(app, runtime)
    try:
        remote = TestClient(app, client=('203.0.113.8', 1234))
        assert remote.get('/api/cluster/servers').status_code == 403
        local = TestClient(app, client=('127.0.0.1', 1234))
        assert local.get('/api/cluster/servers').status_code == 200
        assert local.post('/api/cluster/servers', json={'action': 'add', 'addresses': ['https://new.example']}, headers={'Origin': 'https://evil.example'}).status_code == 403
        assert local.post('/api/cluster/internal/enroll', json={}).status_code == 401
    finally:
        runtime.stop()


def test_cors_updates_when_directory_changes(directory):
    app = FastAPI()
    app.add_middleware(ClusterCors, runtime=directory.runtime)
    @app.get('/outputs/video.mp4')
    def file():
        return {'fixture': True}
    client = TestClient(app)
    directory.change('add', {'addresses': ['https://new.example']})
    response = client.get('/outputs/video.mp4', headers={'Origin': 'https://new.example'})
    assert response.headers['access-control-allow-origin'] == 'https://new.example'


def test_normalization_keeps_ports():
    assert public_address(' HTTPS://EXAMPLE.COM:8443/ ') == 'https://example.com:8443'
