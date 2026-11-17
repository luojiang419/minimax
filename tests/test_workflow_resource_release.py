"""发布资源合同：干净安装必须能下载全部已适配工作流的资源。"""
from pathlib import Path

import pytest

from app.external_models import atomic_json
from scripts.verify_workflow_resources import collect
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
