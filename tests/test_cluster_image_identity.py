from app.cluster import ClusterRuntime
from app.cluster_management import ClusterDirectory
from tests.test_cluster import FakeJobs, config


def test_standalone_mirror_does_not_contact_original_cluster(tmp_path):
    settings=config('B')
    settings.update(queue_node_id='B', image_standalone=True, instance_host='original-host')
    runtime=ClusterRuntime(tmp_path,FakeJobs(),settings)
    try:
        directory=ClusterDirectory(runtime)
        directory.adopt_public_identity('https://new-image.example')
        assert runtime.node_id!='B'
        assert runtime.queue_node_id==runtime.node_id
        assert list(runtime.nodes)==[runtime.node_id]
        assert runtime.nodes[runtime.node_id]['public_url']=='https://new-image.example'
        assert runtime.nodes[runtime.node_id]['code']=='S001'
        assert 'image_standalone' not in runtime.config
    finally:runtime.stop()


def test_worker_clone_keeps_existing_queue_authority(tmp_path):
    settings=config('C')
    settings.update(queue_node_id='B', instance_host='original-host')
    runtime=ClusterRuntime(tmp_path,FakeJobs(),settings)
    try:
        directory=ClusterDirectory(runtime)
        directory.adopt_public_identity('https://new-worker.example')
        assert runtime.node_id!='C'
        assert runtime.queue_node_id=='B'
    finally:runtime.stop()
