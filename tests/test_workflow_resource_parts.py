"""分卷发布源完整性、缓存恢复，以及真实HTTP下载中的分卷损坏恢复。"""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

import pytest

from app.external_models import atomic_json
from app.workflow_center import download_worker, read
from scripts.publish_workflow_resource_parts import prepare_model, restore_part
from tests.test_workflow_center import center as center, weight


def test_registered_resource_receives_new_parts_only_for_same_content(center):
    instance, _, _ = center
    catalog = instance.catalog()
    item = catalog['resources'][0]
    item['parts'] = [{'size': item['bytes'], 'sha256': item['sha256'], 'urls': ['https://modelscope.cn/verified-part']}]
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    instance.change(lambda data: data['resources'].update({'main': {'sha256': item['sha256'],
        'bytes': item['bytes'], 'blocked': True, 'urls': ['https://old-source.invalid/model']}}))
    upgraded = instance.resources()['main']
    assert upgraded['parts'] == item['parts'] and upgraded['downloadable'] and not upgraded['blocked']
    instance.change(lambda data: data['resources']['main'].update(sha256='0'*64))
    changed = instance.resources()['main']
    assert not changed.get('parts') and changed['blocked']


def test_delayed_public_metadata_is_rechecked_without_uploading(monkeypatch):
    from unittest.mock import Mock
    from scripts.publish_workflow_resource_parts import wait_public_part
    lookup = Mock(side_effect=[{}, {'part': {'Size': 10, 'Sha256': 'a'*64}}])
    verify = Mock()
    monkeypatch.setattr('scripts.publish_workflow_resources.remote_files', lookup)
    monkeypatch.setattr('scripts.publish_workflow_resources.verify_range', verify)
    monkeypatch.setattr('scripts.publish_workflow_resource_parts.time.sleep', lambda *_: None)
    wait_public_part('part', {'size': 10, 'sha256': 'a'*64, 'urls': ['https://modelscope.cn/part']})
    assert lookup.call_count == 2 and verify.call_count == 1
    lookup.reset_mock()
    lookup.side_effect = None
    lookup.return_value = {'part': {'Size': 10, 'Sha256': 'b'*64}}
    with pytest.raises(ValueError, match='不同内容，禁止覆盖'):
        wait_public_part('part', {'size': 10, 'sha256': 'a'*64, 'urls': ['https://modelscope.cn/part']})
    assert lookup.call_count == 1


def test_publishing_requires_complete_source_hash_and_restores_only_missing_piece(tmp_path):
    source = tmp_path/'original.bin'
    payload = bytes(range(256))*4096
    source.write_bytes(payload)
    spec = {'filename': source.name, 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
    with pytest.raises(ValueError, match='完整 SHA-256'):
        prepare_model('bad', {**spec, 'sha256': '0'*64}, source, tmp_path/'cache', 65536)
    plan = prepare_model('model', spec, source, tmp_path/'cache', 65536)
    assert plan['sha256'] == spec['sha256'] and sum(p['size'] for p in plan['parts']) == len(payload)
    part = plan['parts'][3]
    Path(part['path']).unlink()
    assert restore_part(plan, part).read_bytes() == payload[part['offset']:part['offset']+part['size']]
    source.write_bytes(b'changed')
    Path(part['path']).unlink()
    with pytest.raises(ValueError, match='原文件已变化'):
        restore_part(plan, part)


@pytest.mark.parametrize('failure', ['cached-piece', 'remote-piece'])
def test_bad_piece_retries_without_redownloading_verified_prefix(center, failure):
    instance, _, _ = center
    payload = weight(instance.root/'source', 'parts.safetensors', payload=b'\x01\x02\x03\x04'*524288).read_bytes()
    pieces = [payload[:1048576], payload[1048576:]]
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            index = int(self.path.removeprefix('/'))
            calls.append(index)
            data = pieces[index]
            if failure == 'remote-piece' and calls == [1]:
                data = data[:-1]+bytes([data[-1]^1])
            self.send_response(200)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        catalog = instance.catalog()
        item = catalog['resources'][0]
        item.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest(), parts=[
            {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
             'urls': [f'http://127.0.0.1:{server.server_port}/{index}']} for index, data in enumerate(pieces)])
        atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
        instance.start('main', spawn=False)
        target = Path(read(instance.task('main'), {})['target'])
        partial = Path(str(target)+'.part')
        partial.write_bytes(payload if failure == 'cached-piece' else pieces[0])
        if failure == 'cached-piece':
            with partial.open('r+b') as output:
                output.seek(len(payload)-1)
                output.write(bytes([payload[-1]^1]))
        download_worker(instance, 'main')
        task = read(instance.task('main'), {})
        assert task['state'] == 'completed', task
        assert calls == ([1] if failure == 'cached-piece' else [1, 1])
        assert target.read_bytes() == payload and instance.resources()['main']['ready']
    finally:
        server.shutdown()
        worker.join()
        server.server_close()
