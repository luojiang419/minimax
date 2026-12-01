"""局域网任务等待自动超分时，不把执行端已过期的采样计时继续下发给其他用户。"""
import time
from types import SimpleNamespace

from app.lan_storage import CollaborationStore
from app.lan_tasks import LanTaskBroker


def test_waiting_auto_upscale_drops_stale_sampling_timing(tmp_path):
    now = time.time()
    raw = {'id': 't1', 'status': 'done', 'message': '生成完成', 'output': '/outputs/a.mp4',
           'started_at': now - 85 * 60, 'completed_at': now - 70 * 60, 'upscale': {'status': 'running'},
           'sampling_timing': {'stage': 'save', 'estimated_completion_at': now - 72 * 60,
                               'completed_steps': 8, 'total_steps': 8}}
    runtime = SimpleNamespace(root=tmp_path, store=CollaborationStore(tmp_path),
                              config=SimpleNamespace(data={'server': None, 'device_id': 'server'}))
    runtime.rpc = lambda *args, **kwargs: {'id': 't1', 'kind': 'video', 'raw_id': 't1', 'owner_id': 'client',
                                           'confirmed': False, 'record': raw}
    runtime.store.save('tasks', 't1', {
        'id': 't1', 'kind': 'video', 'lan': True, 'status': 'running', 'phase': 'h3', 'created_at': now - 86 * 60,
        'owner_id': 'client', 'device_name': 'B', 'user_name': 'b', 'payload': {},
        'node': {'base_url': '', 'device_name': 'server'}, 'cancel_requested': False,
        'sampling_timing': raw['sampling_timing']})
    broker = LanTaskBroker(runtime)
    try:
        broker.sync('t1')
        item = broker.present(runtime.store.get('tasks', 't1'))
    finally:
        broker.stop()
    assert (item['status'], item['phase']) == ('running', 'upscale')
    assert item['upscale'] == {'status': 'running'}
    assert item['sampling_timing'] is None
