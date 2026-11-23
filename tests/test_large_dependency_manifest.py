"""完整cu130清单超过4MiB时仍须完整比较，不能截断后解析。"""
import io
import json

from scripts.installer import check_h3_release as release


def test_remote_complete_manifest_above_four_mib_is_not_truncated(monkeypatch):
    data = {'nodes': {'urls': ['https://example.invalid/h3-nodes.zip']}, 'files': {'large-path-table': 'x' * (5 * 1024 * 1024)}}
    raw = json.dumps(data).encode()
    monkeypatch.setattr(release, '_request', lambda *_: io.BytesIO(raw))
    assert release._remote_manifest(data) == data
