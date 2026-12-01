import hashlib
import os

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
