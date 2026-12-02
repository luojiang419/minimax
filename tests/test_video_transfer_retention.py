import hashlib
import os
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.browser_workbench import install_routes
from app.lan_storage import CollaborationStore
from app.lan_transfer import VideoRetention


def test_received_video_stays_two_hours_and_keeps_its_task(tmp_path, monkeypatch):
    config = tmp_path / 'config'
    config.mkdir()
    (config / 'retain-transferred-videos').touch()
    directory = tmp_path / 'web'
    directory.mkdir()
    original = directory / 'scene.mp4'
    sample = b'video bytes'
    original.write_bytes(sample)
    os.utime(original, (1000, 1000))
    receipt = {'sha256': hashlib.sha256(sample).hexdigest(), 'size': len(sample)}
    store = CollaborationStore(tmp_path)
    retention = VideoRetention(tmp_path, store, directory)
    monkeypatch.setattr('app.lan_transfer.time.time', lambda: 1060)
    assert retention.schedule(['job-id', 'worker-id'], [('/outputs/scene.mp4', receipt)], 1000)
    assert retention.decorate({'id':'job-id','output':'/outputs/scene.mp4'})['output_available']
    retention.sweep(now=8199)
    assert original.exists()
    restarted = VideoRetention(tmp_path, store, directory)
    restarted.sweep(now=8200)
    assert not original.exists()
    for identifier in ('job-id','worker-id'):
        row = restarted.decorate({'id':identifier,'output':'/outputs/scene.mp4','status':'done'})
        assert row['received_local'] and row['status']=='done' and row['output_available'] is False


def test_cleanup_does_not_delete_unreceived_or_replaced_files(tmp_path, monkeypatch):
    config = tmp_path / 'config'
    config.mkdir()
    (config / 'retain-transferred-videos').touch()
    (tmp_path / 'unreceived.mp4').write_bytes(b'unreceived')
    changed = tmp_path / 'changed.mp4'
    changed.write_bytes(b'original')
    store = CollaborationStore(tmp_path)
    retention = VideoRetention(tmp_path, store, tmp_path)
    monkeypatch.setattr('app.lan_transfer.time.time', lambda: 1000)
    receipt = {'sha256': hashlib.sha256(b'original').hexdigest(), 'size': 8}
    assert retention.schedule(['first'], [('/outputs/changed.mp4', receipt)], 1000)
    changed.write_bytes(b'replaced')
    retention.sweep(now=8200)
    assert changed.read_bytes() == b'replaced'
    assert (tmp_path / 'unreceived.mp4').read_bytes() == b'unreceived'


@pytest.mark.parametrize('hours', (2, 4, 6, 12))
def test_paused_cleanup_preserves_existing_and_new_receipts(tmp_path, monkeypatch, hours):
    sample = b'video'
    receipt = {'sha256': hashlib.sha256(sample).hexdigest(), 'size': len(sample)}
    original = tmp_path / 'scene.mp4'
    variant = tmp_path / 'scene-2x.mp4'
    for path in (original, variant):
        path.write_bytes(sample)
        os.utime(path, (1000, 1000))
    store = CollaborationStore(tmp_path)
    store.save('video-cleanup', 'legacy', {'key':'legacy', 'name':original.name,
                                         'cleanup_at':8200, **receipt})
    retention = VideoRetention(tmp_path, store, tmp_path)
    retention.set_hours(0)
    monkeypatch.setattr('app.lan_transfer.time.time', lambda: 1100)
    assert retention.schedule(['job'], [('/outputs/scene-2x.mp4', receipt)], 1000)
    restarted = VideoRetention(tmp_path, store, tmp_path)
    assert restarted.enabled and restarted.hours == 0
    restarted.sweep(now=100000)
    assert all(path.is_file() for path in (original, variant))
    assert restarted.decorate({'id':'job', 'output':'/outputs/scene-2x.mp4'})['output_available']
    restarted.set_hours(hours)
    deadline = 1000 + hours * 3600
    restarted.sweep(now=deadline - 1)
    assert all(path.is_file() for path in (original, variant))
    VideoRetention(tmp_path, store, tmp_path).sweep(now=deadline)
    assert not any(path.exists() for path in (original, variant))


def test_linux_workbench_manages_retention_policy(tmp_path):
    (tmp_path / 'linux-version.json').write_text('{"version":"0.1.34"}', encoding='utf-8')
    retention = VideoRetention(tmp_path, CollaborationStore(tmp_path), tmp_path)
    app = FastAPI()
    app.state.lan = SimpleNamespace(retention=retention)
    install_routes(app, root=tmp_path)
    client = TestClient(app, client=('127.0.0.1', 1024))
    route = '/api/workbench/command/'
    assert client.post(route+'storage_paths', json={}).json()['video_retention_hours'] is None
    assert client.post(route+'set_video_retention', json={'hours':3}).status_code == 400
    assert client.post(route+'set_video_retention', json={'hours':0},
                       headers={'origin':'https://unrelated.invalid'}).status_code == 403
    assert client.post(route+'set_video_retention', json={'hours':0}).json() == {'hours':0}
    assert client.post(route+'storage_paths', json={}).json()['video_retention_hours'] == 0
