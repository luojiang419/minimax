import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import Mock

import psutil
import pytest
from PIL import Image

from app import gpu_pool
from app.comfy_client import ComfyError
from app.job_store import JobStore
from app.jobs import JobManager
from app.linux_updates import write_json
from app.process_lock import InterProcessLock
from app.qwen_node_profile import visible_gpus


@contextmanager
def backend(name):
    state = {'running': [], 'prompts': [], 'cancels': [], 'history': {}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_json(self, value):
            raw = json.dumps(value).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == '/queue':
                self.send_json({'queue_running': state['running'], 'queue_pending': []})
            elif self.path.startswith('/history/'):
                self.send_json(state['history'])
            else:
                self.send_json({})

        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length', 0)))
            if self.path == '/prompt':
                prompt = f'{name}-{len(state["prompts"])}'
                state['prompts'].append(prompt)
                self.send_json({'prompt_id': prompt})
            else:
                state['cancels'].append(self.path)
                self.send_json({'cancelled': True})

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, state
        finally:
            server.shutdown()
            thread.join(timeout=5)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    devices = [{'index': str(i), 'name': 'RTX 5090', 'uuid': f'GPU-device-{i}', 'memory_mib': 32768,
                'compute_cap': '12.0', 'driver': '580.65.06'} for i in range(2)]
    port_records = []
    process = psutil.Process()
    with ExitStack() as stack:
        states = []
        for device in devices:
            port, state = stack.enter_context(backend(device['index']))
            states.append(state)
            port_records.append({'uuid': device['uuid'], 'port': port, 'ready': True,
                                 'pid': process.pid, 'created': process.create_time()})

        def publish():
            write_json(tmp_path/gpu_pool.INVENTORY, {'pid': process.pid, 'created': process.create_time(),
                                                   'updated': time.time(), 'workers': port_records})
        monkeypatch.setattr(gpu_pool, 'worker_port', lambda i: port_records[i]['port'])
        monkeypatch.setenv('MINIMAX_LOCAL_GPU_DEVICES', json.dumps(devices))
        pool = gpu_pool.GpuPool(tmp_path, tmp_path/'outputs')
        publish()
        yield pool, states, port_records, publish


def test_nvidia_device_order_and_empty_mask_are_respected(monkeypatch):
    output = '0,GPU-123,RTX 4090,24576,8.9,580.65.06\n2,GPU-987,RTX 5090,32768,12.0,580.65.06\n'
    monkeypatch.setattr('app.qwen_node_profile.subprocess.check_output', lambda *_args, **_kwargs: output)
    assert [d['index'] for d in visible_gpus({'CUDA_VISIBLE_DEVICES': 'GPU-987,0'})] == ['2', '0']
    assert [d['index'] for d in visible_gpus({'CUDA_VISIBLE_DEVICES': '2,0,-1'})] == ['2', '0']
    assert visible_gpus({'CUDA_VISIBLE_DEVICES': ''}) == []
    assert len(visible_gpus({})) == 2


def test_two_cards_run_and_third_waits(rig):
    pool, states, _, _ = rig
    arrived = threading.Barrier(3)
    release = threading.Event()
    waiting = threading.Event()

    def execute(reserved):
        with pool.lease(waiting.set, lambda: None, timeout=8) as (client, directory, gpu):
            if reserved:
                arrived.wait(timeout=5)
                assert release.wait(5)
            return client.base_url, directory, gpu['index']

    with ThreadPoolExecutor(3) as executor:
        first, second = [executor.submit(execute, True) for _ in range(2)]
        arrived.wait(timeout=5)
        assert [card['state'] for card in pool.snapshot()] == ['busy', 'busy']
        third = executor.submit(execute, False)
        try:
            assert waiting.wait(3)
            assert not third.done()
        finally:
            release.set()
        one, two = first.result(5), second.result(5)
        assert one[0] != two[0] and one[1] != two[1]
        assert third.result(5)[2] in {'0', '1'}
    assert not any(state['prompts'] for state in states)


def test_excludes_raw_busy_dead_and_incompatible_workers(rig):
    pool, states, records, publish = rig
    states[0]['running'] = [[0, 'raw-prompt']]
    with pool.lease(lambda: None, lambda: None, timeout=1) as (_, _, gpu):
        assert gpu['index'] == '1'
    pool.devices[1]['memory_mib'] = 8192
    with pytest.raises(TimeoutError):
        with pool.lease(lambda: None, lambda: None, qwen=True, timeout=.3):
            pytest.fail('不兼容的卡应被跳过')
    records[1]['ready'] = False
    publish()
    assert [card['state'] for card in pool.snapshot()] == ['busy', 'offline']
    assert pool.busy_queues()
    states[0]['running'] = []
    with pool.lease(lambda: None, lambda: None, timeout=1) as (_, _, gpu):
        assert gpu['index'] == '0'
    records[1]['ready'] = True
    publish()
    with InterProcessLock(pool.output/'runtime/clone-gpu.lock', 0):
        with pool.lease(lambda: None, lambda: None, timeout=1) as (_, _, gpu):
            assert gpu['index'] == '1'


def test_threaded_worker_cannot_kill_shared_backend(rig, monkeypatch):
    pool, _, records, publish = rig
    monkeypatch.setattr(gpu_pool, 'linux_start_ticks', lambda pid: 314)
    for record in records:
        record['execution_mode'] = 'threads'
        record['created'] -= 22
        record['start_ticks'] = 314
    publish()

    with pool.lease(lambda: None, lambda: None, timeout=1) as (client, _, _):
        assert client.worker.execution_mode == 'threads'
        with pytest.raises(ComfyError, match='共用进程'):
            client._stop_exclusive_local_backend()
    assert [card['state'] for card in pool.snapshot()] == ['idle', 'idle']


def test_worker_history_cannot_pick_another_cards_output(rig, tmp_path, monkeypatch):
    pool, states, _, _ = rig
    monkeypatch.setattr('app.comfy_client.WEB_OUTPUT_DIR', tmp_path/'web')
    with pool.lease(lambda: None, lambda: None, timeout=1), pool.lease(lambda: None, lambda: None, timeout=1) as (client, _, _):
        client.output_directory = tmp_path/'worker'
        client.output_directory.mkdir()
        (client.output_directory/'video.mp4').write_bytes(b'card-one')
        states[1]['history'] = {'p': {'outputs': {'92': {'videos': [{'filename': 'video.mp4', 'type': 'output'}]}}}}
        assert client._copy_latest_video('p', time.time()).read_bytes() == b'card-one'
        with pytest.raises(ComfyError, match='history'):
            client._copy_latest_video('other', time.time())


def test_h3_job_ids_keep_their_worker_for_cancellation(rig, tmp_path, monkeypatch):
    pool, states, _, _ = rig
    monkeypatch.setattr('app.jobs.ROOT_DIR', pool.root)
    monkeypatch.setattr('app.config.OUTPUT_DIR', pool.output)
    monkeypatch.setattr('app.jobs.WEB_OUTPUT_DIR', tmp_path/'web')
    monkeypatch.setattr('app.jobs.acceleration_mode', lambda: 'standard')
    monkeypatch.setattr('app.jobs.nsfw_enabled', lambda: False)
    monkeypatch.setattr('app.h3_auto_acceleration.ensure_policy', lambda *_args, **_kwargs: {'automatic': False})
    monkeypatch.setattr('app.workflow_center.Center.resolve', lambda *_args, **_kwargs: None)
    accepted = threading.Barrier(3)
    release = threading.Event()

    def run_prompt(client, graph, *, on_submitted, **_kwargs):
        prompt = client._post_json('/prompt', b'{}')['prompt_id']
        on_submitted(prompt)
        accepted.wait(timeout=5)
        if not release.wait(5):
            raise TimeoutError('等待夹具释放超时')
        path = tmp_path/f'{prompt}.mp4'
        path.touch()
        return path

    monkeypatch.setattr(gpu_pool.WorkerClient, 'run_prompt', run_prompt)
    manager = JobManager(store=JobStore(tmp_path/'jobs.sqlite3'), library=Mock(), migrate_legacy=False)
    request = {'mode': 'keyframes', 'prompt': 'A paper boat', 'resolution': '0.2MP 16:9 - 608x352',
               'duration': 2, 'steps': 12, 'seed': 2, 'workflow_id': '__legacy__'}
    try:
        jobs = [manager.create(request) for _ in range(2)]
        accepted.wait(timeout=5)
        assert {manager.get(job.id).gpu_index for job in jobs} == {'0', '1'}
        index = int(manager.get(jobs[1].id).gpu_index)
        manager.cancel(jobs[1].id)
        assert states[index]['cancels'] == [f'/api/jobs/{index}-0/cancel']
        assert states[1-index]['cancels'] == []
    finally:
        release.set()
        manager._executor.shutdown()
    assert manager.get(jobs[0].id).status == 'done'
    assert manager.get(jobs[1].id).status == 'canceled'


def test_qwen_image_runs_on_secondary_while_primary_is_reserved(rig, tmp_path, monkeypatch):
    from app.image_studio import ImageRequest, ImageStudio

    pool, states, _, _ = rig
    monkeypatch.setattr('app.image_studio.OUTPUT_DIR', pool.output)
    monkeypatch.setattr('app.workflow_center.Center.resolve', lambda *_args, **_kwargs: None)
    monkeypatch.setattr(ImageStudio, 'status', lambda *_args, **_kwargs: {'ready': True})
    monkeypatch.setattr(gpu_pool.WorkerClient, 'prepare_image_backend', lambda *_args: None)
    png = io.BytesIO()
    Image.new('RGB', (512, 512)).save(png, 'PNG')

    def execute(studio, graph, job):
        studio.comfy._post_json('/prompt', b'{}')
        return png.getvalue()

    monkeypatch.setattr(ImageStudio, 'execute', execute)
    studio = ImageStudio(Mock(), tmp_path/'images', gpu_pool=pool)
    with InterProcessLock(pool.output/'runtime/clone-gpu.lock', 0):
        try:
            job = studio.create(ImageRequest(prompt='一艘纸船', size='512x512', steps=8, seed=7))
            studio._futures[job['id']].result(timeout=5)
        finally:
            studio.executor.shutdown(wait=True)
    saved = studio.get('jobs', job['id'])
    assert (saved['status'], saved['gpu_index']) == ('completed', '1')
    assert states[0]['prompts'] == [] and states[1]['prompts'] == ['1-0']


def test_openjutsu_preserves_output_directory_of_the_assigned_worker(rig, tmp_path, monkeypatch):
    from app import openjutsu_center

    pool, states, _, _ = rig
    monkeypatch.setattr(openjutsu_center, 'OUTPUT_DIR', pool.output)
    monkeypatch.setattr(openjutsu_center, 'build', lambda *_: {'save': {}})
    monkeypatch.setattr(openjutsu_center, 'inspect', lambda *_: {'ok': True})
    monkeypatch.setattr('app.comfy_progress.ProgressObserver', lambda *_args, **_kwargs: Mock())
    monkeypatch.setattr('app.clone_center.probe', lambda _: {'width': 512, 'height': 512})
    monkeypatch.setattr(gpu_pool.WorkerClient, 'prepare_h3_models', lambda *_args: None)
    monkeypatch.setattr(gpu_pool.WorkerClient, '_ensure_generation_budget', lambda *_args: None)
    manager = openjutsu_center.OpenjutsuManager(SimpleNamespace(jobs=SimpleNamespace(gpu_pool=pool)),
                                               Mock(), root=tmp_path/'clone')
    monkeypatch.setattr(manager, 'validate', lambda value: value)
    monkeypatch.setattr(manager, 'prepare_files', lambda *_args: ('source.mp4', []))
    monkeypatch.setattr(manager, 'prepare_models', lambda *_args: None)
    monkeypatch.setattr(manager, 'publish_work', lambda *_args: '/outputs/clone.mp4')
    capture = Mock(return_value=tmp_path/'clone.mp4')
    monkeypatch.setattr(manager, 'result_file', capture)
    states[1]['history']['1-0'] = {'status': {'status_str': 'success', 'completed': True}}
    with InterProcessLock(pool.output/'runtime/clone-gpu.lock', 0):
        try:
            task = manager.submit({'mode': 'simple'})
            manager.futures[task['id']].result(timeout=5)
        finally:
            manager.executor.shutdown(wait=True)
            manager.upscale_executor.shutdown(wait=True)
    saved = manager.get(task['id'])
    assert (saved['status'], saved['gpu_index']) == ('done', '1')
    assert capture.call_args.args[3].name == pool.devices[1]['uuid']
    assert states[0]['prompts'] == [] and states[1]['prompts'] == ['1-0']
