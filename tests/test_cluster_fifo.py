import json
import sqlite3
import time
import uuid
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from app.cluster import ClusterStore
from tests import test_cluster as helpers


@pytest.fixture
def nodes(tmp_path):
    fixture = helpers.cluster.__wrapped__(tmp_path)
    nodes, _ = next(fixture)
    nodes['C'].nodes['C']['slots'] = 2
    try:
        yield nodes
    finally:
        try:
            next(fixture)
        except StopIteration:
            pass


def track(nodes, create=None):
    calls = []
    for node in nodes.values():
        original = node.jobs.create
        def ordered(payload, request_id=None, original=original):
            calls.append(request_id)
            return create(payload, request_id) if create else original(payload, request_id=request_id)
        node.jobs.create = ordered
    return calls


def test_fifo_admission_and_refill_keep_three_cards_parallel(nodes):
    origin = nodes['B']
    calls = track(nodes)
    ids = [origin.submit({'prompt': str(i)})['id'] for i in range(6)]
    # 节点探测故意乱序完成，时间戳也倒置，仍由持久序号决定出队。
    request = origin._request
    def delayed(node, method, path, data=None, timeout=12):
        if node == 'C' and path.endswith('/health'):
            time.sleep(.01)
        return request(node, method, path, data, timeout)
    origin._request = delayed
    for index, identifier in enumerate(ids):
        record = json.loads(origin.store.get(identifier)['record'])
        record['created_at'] = 100 - index
        origin.store.update(identifier, record)
    origin.tick()
    assert calls == ids[:3]
    assert sum(len(n.jobs.list_active_jobs()) for n in nodes.values()) == 3
    for finished, expected in zip([ids[2], ids[0], ids[1]], ids[3:]):
        worker = next(n for n in nodes.values() if n.jobs.get(finished))
        worker.jobs.get(finished).status = 'done'
        origin.tick()
        assert calls[-1] == expected
    assert calls == ids
    assert [json.loads(origin.store.get(i)['record'])['dispatch_order'] for i in ids] == list(range(1, 7))


@dataclass
class WaitingJob(helpers.FakeJob):
    gpu_index: str | None = None
    started_at: float | None = None


def test_accepted_head_must_acquire_gpu_before_next_is_dispatched(nodes):
    origin = nodes['B']
    for node in nodes.values():
        node.jobs.gpu_pool = SimpleNamespace(enabled=False, devices=[{'index': '0'}])
    calls = []
    for node in nodes.values():
        def create(payload, request_id=None, node=node):
            calls.append(request_id)
            job = WaitingJob(request_id, status='running', started_at=10)
            node.jobs.data[request_id] = job
            return job
        node.jobs.create = create
    ids = [origin.submit({'prompt': str(i)})['id'] for i in range(3)]
    for _ in range(3):
        origin.tick()
    assert calls == ids[:1]  # running准备资源不等于已经拿到显卡。
    for index in range(3):
        current = next(n.jobs.get(ids[index]) for n in nodes.values() if n.jobs.get(ids[index]))
        current.gpu_index = str(index % 2)
        current.started_at = 20 + index
        origin.tick()
        assert calls == ids[:min(3, index + 2)]
    assert sum(len(n.jobs.list_active_jobs()) for n in nodes.values()) == 3


def test_canceled_head_is_skipped_without_blocking_fifo(nodes):
    origin = nodes['B']
    calls = track(nodes)
    ids = [origin.submit({'prompt': str(i)})['id'] for i in range(4)]
    origin.cancel(ids[0])
    origin.tick()
    assert calls == ids[1:]


def test_queue_sequence_and_dispatch_metadata_survive_reopen(tmp_path):
    store = ClusterStore(tmp_path/'jobs.db')
    ids = [str(uuid.uuid4()) for _ in range(3)]
    for identifier in ids:
        store.submit(identifier, {'prompt': identifier})
    first = json.loads(store.get(ids[0])['record'])
    first.update(dispatch_order=1, dispatched_at=123)
    store.update(ids[0], first)
    store.update(ids[0], {'status': 'running'})
    restored = ClusterStore(store.path)
    assert [r['queue_sequence'] for r in restored.rows()] == [1, 2, 3]
    record = json.loads(restored.get(ids[0])['record'])
    assert (record['submission_sequence'], record['dispatch_order'], record['dispatched_at']) == (1, 1, 123)
    restored.delete(ids[1])
    assert restored.submit(str(uuid.uuid4()), {'prompt': 'next'})['submission_sequence'] == 4


def test_existing_queue_is_migrated_in_insertion_order(tmp_path):
    path = tmp_path/'old.db'
    ids = [str(uuid.uuid4()) for _ in range(3)]
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE cluster_jobs(id TEXT PRIMARY KEY,fingerprint TEXT,payload TEXT,record TEXT,node TEXT,cancel INTEGER DEFAULT 0,deleted INTEGER DEFAULT 0)')
        for identifier in ids:
            db.execute('INSERT INTO cluster_jobs(id,fingerprint,payload,record) VALUES(?,?,?,?)',
                       (identifier, identifier, '{}', json.dumps({'id': identifier, 'status': 'queued'})))
    store = ClusterStore(path)
    assert [(r['id'], r['queue_sequence']) for r in store.rows()] == list(zip(ids, [1, 2, 3]))
