"""视频取得GPU锁后，空闲独立图片后端必须完成缓存释放屏障。"""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import psutil
import pytest

from app.comfy_client import ComfyClient, ComfyError
from app.gpu_scheduler import mark_image_models, release_image_models


@pytest.fixture
def backend(tmp_path, monkeypatch):
    root = tmp_path
    output = root/'outputs'
    record = output/'runtime/workflow-backend/process.json'
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({'pid': 12345, 'created': 100, 'port': 18191}))
    process = Mock(pid=12345)
    process.create_time.return_value = 100
    process.cmdline.return_value = ['python', '-m', 'app.workflow_runtime', '--serve', '--root', str(root)]
    listeners = [SimpleNamespace(pid=12345, status=psutil.CONN_LISTEN, laddr=SimpleNamespace(port=18191))]
    monkeypatch.setattr('app.gpu_scheduler.psutil.Process', lambda *_: process)
    monkeypatch.setattr('app.gpu_scheduler.psutil.net_connections', lambda **_: listeners)
    monkeypatch.setattr('app.config.COMFY_HOST', '127.0.0.1')
    events = []
    def get(client, path, **_):
        assert path == '/queue'
        events.append(('queue', client.base_url))
        return {}
    monkeypatch.setattr(ComfyClient, '_get_json', get)
    monkeypatch.setattr(ComfyClient, 'free_memory', lambda client: events.append(('free', client.base_url)))
    monkeypatch.setattr(ComfyClient, 'release_cache_between_jobs', lambda client: events.append(('barrier', client.base_url)))
    return output, record, process, listeners, events


@pytest.mark.parametrize('marked', [False, True])
def test_standalone_cache_is_released_without_starting_backend_even_if_marker_was_lost(backend, marked):
    output, _, _, _, events = backend
    primary = Mock(base_url='http://127.0.0.1:8188')
    primary.release_models_for_switch.side_effect = lambda: events.append(('primary', 'shared'))
    if marked:
        mark_image_models(output)
    assert release_image_models(output, primary)
    assert [event[0] for event in events] == ['queue', 'free', 'barrier', 'barrier'] + (['primary'] if marked else [])
    assert all(url == 'http://127.0.0.1:18191' for _, url in events[:4])
    assert not (output/'runtime/image-model-resident.json').exists()
    if not marked:
        primary.ensure_running.assert_not_called()


@pytest.mark.parametrize('invalid', ['dead', 'reused-pid', 'other-root', 'other-module', 'other-listener', 'bad-port', 'remote', 'remote-client'])
def test_unowned_stopped_or_remote_backend_is_never_cleaned(backend, monkeypatch, invalid):
    output, record, process, listeners, events = backend
    if invalid == 'dead':
        monkeypatch.setattr('app.gpu_scheduler.psutil.Process', Mock(side_effect=psutil.NoSuchProcess(12345)))
    elif invalid == 'reused-pid':
        process.create_time.return_value = 101
    elif invalid == 'other-root':
        process.cmdline.return_value[-1] = str(output/'another-project')
    elif invalid == 'other-module':
        process.cmdline.return_value[2] = 'another.app'
    elif invalid == 'other-listener':
        listeners[0].pid = 67890
    elif invalid == 'bad-port':
        record.write_text(json.dumps({'pid': 12345, 'created': 100, 'port': '18191'}))
    elif invalid == 'remote':
        monkeypatch.setattr('app.config.COMFY_HOST', 'node.example.com')
    primary = Mock(base_url='http://node.example.com:8188' if invalid == 'remote-client' else 'http://127.0.0.1:8188')
    assert not release_image_models(output, primary)
    assert not events


@pytest.mark.parametrize('failure', ['busy', 'cleanup'])
def test_video_cannot_cross_failed_or_busy_image_cleanup_barrier(backend, monkeypatch, failure):
    output, _, _, _, events = backend
    mark_image_models(output)
    if failure == 'busy':
        monkeypatch.setattr(ComfyClient, '_get_json', lambda *_a, **_k: {'queue_running': [[0, 'image']]})
    else:
        monkeypatch.setattr(ComfyClient, 'release_cache_between_jobs', Mock(side_effect=ComfyError('清理失败')))
    primary = Mock(base_url='http://127.0.0.1:8188')
    with pytest.raises(ComfyError):
        release_image_models(output, primary)
    assert (output/'runtime/image-model-resident.json').exists()
    primary.ensure_running.assert_not_called()
    primary.release_models_for_switch.assert_not_called()
    if failure == 'busy':
        assert not events


def test_moss_uses_registered_port_from_settings_and_same_cleanup_barrier(backend):
    output, record, process, _, events = backend
    record.unlink()
    moss = output/'runtime/moss-backend/process.json'
    moss.parent.mkdir(parents=True)
    moss.write_text(json.dumps({'pid': 12345, 'created': 100}))
    config = output.parent/'config/moss-runtime.json'
    config.parent.mkdir()
    config.write_text(json.dumps({'port': 18191}))
    process.cmdline.return_value[2] = 'app.moss_runtime'
    assert release_image_models(output, Mock(base_url='http://127.0.0.1:8188'))
    assert [event[0] for event in events] == ['queue', 'free', 'barrier', 'barrier']
