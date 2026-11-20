import json
import uuid

import pytest

from app.cluster import ClusterUnavailable
from tests import test_cluster as helpers


@pytest.fixture
def global_nodes(tmp_path):
    fixture = helpers.cluster.__wrapped__(tmp_path)
    nodes, offline = next(fixture)
    for node in nodes.values():
        node.config['queue_node_id'] = 'B'
    nodes['C'].nodes['C']['slots'] = 2
    original = nodes['B']._request
    def transport(node, method, path, data=None, timeout=12):
        if node in offline:
            raise ClusterUnavailable('offline')
        if path.endswith('/submit'):
            return nodes[node].enqueue(data['id'], data['payload'], data.get('entry_node'))
        if '/record/' in path:
            return {'job': nodes[node].get_record(path.rsplit('/', 1)[-1])}
        return original(node, method, path, data, timeout)
    for node in nodes.values():
        node._request = transport
    try:
        yield nodes, offline
    finally:
        try:
            next(fixture)
        except StopIteration:
            pass


def test_two_entries_share_one_fifo_sequence_and_three_gpu_slots(global_nodes):
    nodes, _ = global_nodes
    calls = []
    for node in nodes.values():
        original = node.jobs.create
        def create(payload, request_id=None, original=original):
            calls.append(request_id)
            return original(payload, request_id=request_id)
        node.jobs.create = create
    ids = [nodes[entry].submit({'prompt': str(i)})['id'] for i, entry in enumerate(['B','C']*3)]
    assert len(nodes['B'].store.rows()) == 6 and nodes['C'].store.rows() == []
    assert [nodes['C'].get_record(i)['submission_sequence'] for i in ids] == [1,2,3,4,5,6]
    assert [nodes['B'].get_record(i)['entry_node'] for i in ids] == ['B','C']*3
    nodes['C'].tick()  # 入口C不能独立抢占全局任务。
    assert not calls
    nodes['B'].tick()
    assert calls == ids[:3]
    assert sum(len(n.jobs.list_active_jobs()) for n in nodes.values()) == 3
    for finished in ids[:3]:
        worker = next(n for n in nodes.values() if n.jobs.get(finished))
        worker.jobs.get(finished).status = 'done'
        nodes['B'].tick()
    assert calls == ids
    assert [nodes['C'].get_record(i)['dispatch_order'] for i in ids] == [1,2,3,4,5,6]


def test_global_queue_unavailable_never_creates_split_local_queue(global_nodes):
    nodes, offline = global_nodes
    offline.add('B')
    with pytest.raises(ClusterUnavailable):
        nodes['C'].submit({'prompt': 'must stay ordered'})
    assert nodes['C'].store.rows() == [] and not nodes['C'].jobs.calls


def test_same_request_id_retried_at_other_entry_does_not_duplicate(global_nodes):
    nodes, _ = global_nodes
    identifier = str(uuid.uuid4())
    first = nodes['C'].submit({'prompt': 'same'}, identifier)
    second = nodes['B'].submit({'prompt': 'same'}, identifier)
    assert first['id'] == second['id'] and first['submission_sequence'] == second['submission_sequence'] == 1
    assert first['entry_node'] == second['entry_node'] == 'C'
    assert len(nodes['B'].store.rows()) == 1 and nodes['C'].store.rows() == []


def test_image_payload_uses_same_global_queue_without_exporting_references(global_nodes):
    nodes, _ = global_nodes
    payload = {'_cluster_kind': 'image', 'prompt': 'image', 'image_request': {'prompt': 'image', 'image': ['private-data']},
               'image_principal': {'id': 'owner', 'role': 'api'}}
    image = nodes['C'].submit(payload)
    video = nodes['B'].submit({'prompt': 'video'})
    assert (image['submission_sequence'], video['submission_sequence']) == (1, 2)
    assert 'image_request' not in nodes['C'].get_record(image['id'])
    assert json.loads(nodes['B'].store.get(image['id'])['payload'])['image_request']['image'] == ['private-data']
