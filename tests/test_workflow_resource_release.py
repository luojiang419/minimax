"""发布资源合同：干净安装必须能下载全部已适配工作流的资源。"""
from pathlib import Path
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from unittest.mock import Mock

import pytest
import requests

from app.external_models import atomic_json
from scripts.verify_workflow_resources import collect, verify_asset_range
from tests.test_workflow_center import center as center


def test_every_shipped_workflow_has_domestic_resources():
    report = collect(Path(__file__).resolve().parents[1])
    assert report['supported_workflows'] > 0


def test_missing_source_and_blocked_required_resource_stop_release(center):
    instance, _, _ = center
    with pytest.raises(ValueError, match='缺少魔塔来源'):
        collect(instance.root)
    catalog = instance.catalog()
    for item in catalog['resources']:
        item['urls'] = ['https://modelscope.cn/models/fixture/model/resolve/master/'+item['filename']]
    catalog['resources'][0]['blocked'] = True
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    with pytest.raises(ValueError, match='可用预设引用了未公开资源'):
        collect(instance.root)


def test_optional_restricted_resource_does_not_block_available_workflows(center):
    instance, _, _ = center
    catalog = instance.catalog()
    for item in catalog['resources']:
        item['urls'] = ['https://modelscope.cn/models/fixture/model/resolve/master/'+item['filename']]
    catalog['resources'].append({'id': 'purchased-optional', 'filename': 'optional.safetensors', 'blocked': True})
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    atomic_json(instance.root/'scripts/clone-depth-runtime.json', {})
    report = collect(instance.root)
    assert report['unavailable_optional'] == ['purchased-optional']


def test_incomplete_parts_cannot_pass_source_release_gate(center):
    instance, _, _ = center
    catalog = instance.catalog()
    for item in catalog['resources']:
        item['urls'] = ['https://modelscope.cn/models/fixture/model/resolve/master/'+item['filename']]
    catalog['resources'][0]['parts'] = [{'size': 1, 'sha256': '0'*64,
        'urls': ['https://modelscope.cn/models/fixture/model/resolve/master/missing-part']}]
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    with pytest.raises(ValueError, match='分卷总大小'):
        collect(instance.root)


def test_public_range_retries_truncated_body_and_still_checks_nonzero_offset(monkeypatch):
    payload = b'x' * (1048576 + 128)
    ranges = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            value = self.headers['Range']
            ranges.append(value)
            start, end = map(int, value.removeprefix('bytes=').split('-'))
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{len(payload)}')
            self.send_header('Content-Length', str(end-start+1))
            self.end_headers()
            if len(ranges) > 1:
                self.wfile.write(payload[start:end+1])

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    monkeypatch.setattr('scripts.verify_workflow_resources.time.sleep', lambda *_: None)
    try:
        verify_asset_range({'id': 'model-part', 'url': f'http://127.0.0.1:{server.server_port}/model',
                            'size': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()})
        assert ranges == ['bytes=0-63', 'bytes=0-63', 'bytes=1048576-1048639']
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


def test_persistent_public_network_failure_stops_after_three_attempts_with_asset_context(monkeypatch):
    failure = Mock(side_effect=requests.ConnectionError('connection interrupted'))
    monkeypatch.setattr('scripts.publish_workflow_resources.verify_range', failure)
    monkeypatch.setattr('scripts.verify_workflow_resources.time.sleep', lambda *_: None)
    with pytest.raises(ValueError, match='model-part.*modelscope.cn.*connection interrupted'):
        verify_asset_range({'id': 'model-part', 'url': 'https://modelscope.cn/models/fixture/part',
                            'size': 64, 'sha256': 'a'*64})
    assert failure.call_count == 3


@pytest.mark.parametrize('error', [ValueError('SHA mismatch'), requests.HTTPError('404 not found')])
def test_public_integrity_and_permanent_http_failures_are_not_retried(monkeypatch, error):
    failure = Mock(side_effect=error)
    monkeypatch.setattr('scripts.publish_workflow_resources.verify_range', failure)
    with pytest.raises(type(error), match=str(error)):
        verify_asset_range({'id': 'model-part', 'url': 'https://modelscope.cn/models/fixture/part',
                            'size': 64, 'sha256': 'a'*64})
    failure.assert_called_once()
