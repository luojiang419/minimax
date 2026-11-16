from concurrent.futures import ThreadPoolExecutor

from app.cluster import build_view
from app.cluster_management import ClusterDirectory
from tests.test_cluster import config, FakeJobs
from app.cluster import ClusterRuntime
from tests import test_cluster as cluster_tests
import pytest


@pytest.fixture
def mesh(tmp_path):
    yield from cluster_tests.cluster.__wrapped__(tmp_path)


def test_any_peer_keeps_its_own_queue_when_a_is_offline(mesh):
    nodes, offline = mesh
    offline.add('A')
    identifier = nodes['B'].submit({'prompt': 'B independent'})['id']
    assert nodes['B'].store.get(identifier)
    assert nodes['A'].store.get(identifier) is None
    for _ in range(4):
        nodes['B'].tick()
    assigned = nodes['B'].store.get(identifier)['node']
    assert assigned in {'B', 'C'}
    assert nodes[assigned].jobs.get(identifier).status == 'running'


def test_two_schedulers_cannot_overbook_one_gpu(mesh):
    nodes, _ = mesh
    first = nodes['A'].submit({'prompt': 'from A'})['id']
    second = nodes['C'].submit({'prompt': 'from C'})['id']
    nodes['A'].store.assign(first, 'B')
    nodes['C'].store.assign(second, 'B')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda origin: nodes[origin]._sync_node('B'), ('A','C')))
    assert len(nodes['B'].jobs.calls) == 1
    assignments = [nodes['A'].store.get(first)['node'], nodes['C'].store.get(second)['node']]
    assert assignments.count('B') == 1 and assignments.count(None) == 1


def test_task_views_are_shared_without_proxying_through_a(mesh):
    nodes, _ = mesh
    identifier = nodes['B'].submit({'prompt': 'from B'})['id']
    nodes['A'].sync_peer('B')
    assert nodes['A'].get_record(identifier)['origin_node'] == 'B'
    assert identifier in {j['id'] for j in build_view(nodes['A'], '/api/jobs', {})['items']}
    assert nodes['A'].store.get(identifier) is None


def test_directory_edits_and_additions_merge_from_both_sides(tmp_path):
    runtimes = {key: ClusterRuntime(tmp_path/key, FakeJobs(), config(key)) for key in ('A','B')}
    try:
        a, b = [ClusterDirectory(runtimes[key]) for key in ('A','B')]
        a.change('add', {'addresses':['https://gpu-one.example']})
        b.change('add', {'addresses':['https://gpu-two.example']})
        a.merge(b.snapshot());b.merge(a.snapshot());a.merge(b.snapshot())
        ar, br = a.rows()['items'], b.rows()['items']
        assert {r['public_url']:r['code'] for r in ar} == {r['public_url']:r['code'] for r in br}
        assert len({r['code'] for r in ar}) == len(ar)
        b.change('edit', {'id':'B','name':'从 B 修改'})
        a.merge(b.snapshot())
        assert a.runtime.nodes['B']['name']=='从 B 修改'
        assert a.runtime.config['coordinator_id']=='A' and b.runtime.config['coordinator_id']=='B'
    finally:
        for runtime in runtimes.values():runtime.stop()


def test_same_public_address_has_same_stable_identity_across_peers(tmp_path):
    runtimes = [ClusterRuntime(tmp_path/key, FakeJobs(), config(key)) for key in ('A','B')]
    try:
        identities=[]
        for runtime in runtimes:
            directory=ClusterDirectory(runtime)
            rows=directory.change('add',{'addresses':['https://same-gpu.example']})['items']
            identities.append(rows[-1]['id'])
        assert identities[0]==identities[1]
    finally:
        for runtime in runtimes:runtime.stop()


def test_cloned_image_adopts_its_own_public_workbench_address(tmp_path):
    runtime = ClusterRuntime(tmp_path, FakeJobs(), config('B'))
    try:
        directory = ClusterDirectory(runtime)
        clone_config = dict(runtime.config, instance_host='old-image-host')
        directory.apply(clone_config)
        assert runtime.image_clone
        directory.adopt_public_identity('https://new-instance.example:8443/')
        assert runtime.node_id != 'B'
        assert runtime.nodes[runtime.node_id]['public_url']=='https://new-instance.example:8443'
        assert runtime.nodes['B']['public_url']=='https://b.example'
        assert not runtime.image_clone
        identifier=runtime.node_id
        directory.adopt_public_identity('https://another-alias.example')
        assert runtime.node_id==identifier
    finally:
        runtime.stop()


def test_new_frontend_announces_itself_to_already_known_peers(tmp_path):
    a = ClusterRuntime(tmp_path/'A', FakeJobs(), config('A'))
    clone = ClusterRuntime(tmp_path/'clone', FakeJobs(), config('B'))
    try:
        da, dc = ClusterDirectory(a), ClusterDirectory(clone)
        a.directory, clone.directory = da, dc
        dc.apply(dict(clone.config, instance_host='old-image-host'))
        dc.adopt_public_identity('https://new-public-workbench.example')
        identifier = clone.node_id
        assert identifier not in a.nodes
        def transport(node, method, path, data=None, timeout=12):
            if path.endswith('/export'):
                return {'items': a.export_records(), 'directory': da.snapshot()}
            if path.endswith('/merge'):
                da.merge(data)
                return {'merged': True}
            raise AssertionError(path)
        clone._request = transport
        clone.sync_peer('A')
        assert a.nodes[identifier]['public_url']=='https://new-public-workbench.example'
    finally:
        a.stop();clone.stop()


def test_restored_server_overrides_older_delete_tombstones(tmp_path):
    a = ClusterRuntime(tmp_path/'A', FakeJobs(), config('A'))
    b = ClusterRuntime(tmp_path/'B', FakeJobs(), config('B'))
    try:
        da, db = ClusterDirectory(a), ClusterDirectory(b)
        db.change('delete', {'id':'C'})
        da.merge(db.snapshot())
        assert a.nodes['C']['deleted']
        da.change('add', {'addresses':['https://c.example']})
        db.merge(da.snapshot())
        assert not b.nodes['C']['deleted']
        assert b.nodes['C']['enabled']
    finally:
        a.stop();b.stop()
