"""托管节点的每卡执行租约，主卡继续与本机辅助推理共用原有锁。"""
from __future__ import annotations

import json
import os
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

import psutil

from .comfy_client import ComfyClient, ComfyError
from .config import COMFY_OUTPUT_DIR
from .linux_process_identity import linux_start_ticks
from .process_lock import InterProcessLock
from .qwen_node_profile import capability, model_for_gpu

MAX_GPU_WORKERS = 16
INVENTORY = 'outputs/runtime/gpu-workers.json'
EXTRA_BASE_PORT = 18200


def worker_port(position):
    primary = int(os.environ.get('MINIMAX_COMFY_PORT', '8188'))
    if position == 0:
        return primary
    base = int(os.environ.get('MINIMAX_GPU_WORKER_PORT_BASE', str(EXTRA_BASE_PORT)))
    if not 1024 <= base <= 65535 - MAX_GPU_WORKERS:
        raise ValueError('GPU worker 起始端口超出可用范围')
    port = base + position - 1
    return port + (base <= primary <= port)


def worker_output(output, uuid, primary):
    return output if primary else output.with_name(output.name + '-gpu-workers') / uuid


def live_process(pid, created, start_ticks=None):
    try:
        process = psutil.Process(pid)
        matches_start = (linux_start_ticks(pid) == start_ticks if start_ticks is not None
                         else process.create_time() == created)
        if matches_start and process.status() != psutil.STATUS_ZOMBIE:
            return process
    except (OSError, TypeError, ValueError, psutil.Error):
        pass
    return None


def read_inventory(root):
    try:
        value = json.loads((root / INVENTORY).read_text(encoding='utf-8'))
        if time.time() - value['updated'] <= 10 and live_process(
                value['pid'], value['created'], value.get('start_ticks')) is not None:
            return value['workers']
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


@dataclass(frozen=True)
class Worker:
    uuid: str
    port: int
    pid: int
    created: float
    primary: bool
    execution_mode: str = 'processes'
    start_ticks: int | None = None


class WorkerClient(ComfyClient):
    def __init__(self, worker, output=COMFY_OUTPUT_DIR):
        super().__init__()
        self.worker = worker
        self.base_url = f'http://127.0.0.1:{worker.port}'
        self.output_directory = worker_output(output, worker.uuid, worker.primary)
        self.strict_output = True
        self.gpu_uuid = worker.uuid

    def _process_or_fail(self):
        process = live_process(self.worker.pid, self.worker.created, self.worker.start_ticks)
        if process is None:
            raise ConnectionError('任务绑定的 GPU worker 已退出，请重新提交')
        return process

    def _get_json(self, *args, **kwargs):
        self._process_or_fail()
        return super()._get_json(*args, **kwargs)

    def _post(self, *args, **kwargs):
        self._process_or_fail()
        return super()._post(*args, **kwargs)

    def ensure_running(self):
        if not self._is_ready():
            raise ComfyError('任务绑定的 GPU worker 暂不可用')

    def prepare_external_backend(self):
        if 'MiniMaxExternalModels' not in self._get_json('/object_info'):
            raise ComfyError('当前 GPU worker 缺少外部模型路径桥')

    def _stop_exclusive_local_backend(self, *, source='exclusive_backend_recovery'):
        if self.worker.execution_mode == 'threads':
            raise ComfyError('这个执行槽与其他卡共用进程。请先取消该任务，整组重启会等待队列空闲。')
        process = self._process_or_fail()
        children = process.children(recursive=True)
        for child in children:
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        process.terminate()


def qwen_profile(device):
    return model_for_gpu(device), 7.5 <= capability(device) < 8, device['memory_mib'] <= 18 * 1024


class GpuPool:
    def __init__(self, root, output, devices=None):
        self.root = Path(root)
        self.output = Path(output)
        self.devices = devices if devices is not None else json.loads(os.environ.get('MINIMAX_LOCAL_GPU_DEVICES', '[]'))
        self.enabled = len(self.devices) > 1
        self._turn = 0
        self._claim_lock = Lock()

    @property
    def parallelism(self):
        return max(1, len(self.devices))

    def _workers(self):
        inventory = read_inventory(self.root)
        if inventory is None:
            return {}
        by_id = {row['uuid']: row for row in inventory}
        workers = {}
        for position, device in enumerate(self.devices):
            uuid = device['uuid']
            row = by_id.get(uuid)
            if row and row['ready'] and row['port'] == worker_port(position) and live_process(
                    row['pid'], row['created'], row.get('start_ticks')):
                workers[uuid] = Worker(uuid, row['port'], row['pid'], row['created'], position == 0,
                                       row.get('execution_mode', 'processes'), row.get('start_ticks'))
        return workers

    def ready_client(self, *, primary_only=False):
        workers = self._workers()
        for worker in workers.values():
            if not primary_only or worker.primary:
                return WorkerClient(worker)
        return None

    def _available(self, worker):
        with_queue = self._queue(worker)
        return with_queue is not None and not any(with_queue[key] for key in ('queue_running', 'queue_pending'))

    @staticmethod
    def _queue(worker):
        try:
            result = WorkerClient(worker)._get_json('/queue', timeout=1)
            if isinstance(result, dict) and all(isinstance(result.get(key), list) for key in ('queue_running', 'queue_pending')):
                return result
        except (OSError, ValueError):
            pass
        return None

    def _directory(self, worker):
        return self.output if worker.primary else self.output / 'gpu-workers' / worker.uuid

    def _lock(self, worker):
        return InterProcessLock(self._directory(worker) / 'runtime/clone-gpu.lock', 0)

    def snapshot(self):
        workers = self._workers() if self.enabled else {}
        status = []
        for position, device in enumerate(self.devices):
            worker = workers.get(device['uuid'])
            state = 'offline'
            if worker:
                try:
                    with self._lock(worker):
                        queue = self._queue(worker)
                        if queue is not None:
                            state = 'busy' if queue['queue_pending'] or queue['queue_running'] else 'idle'
                except TimeoutError:
                    state = 'busy'
            status.append({'index': device['index'], 'name': device['name'], 'memory_mib': device['memory_mib'],
                           'primary': position == 0, 'state': state})
        return status

    def busy_queues(self):
        for worker in self._workers().values():
            queue = self._queue(worker)
            if queue is None or queue['queue_running'] or queue['queue_pending']:
                return True
        return False

    def free_memory(self):
        workers = self._workers()
        if not workers:
            raise RuntimeError('当前没有可用的 GPU worker')
        try:
            with ExitStack() as locks:
                for worker in workers.values():
                    locks.enter_context(self._lock(worker))
                    if not self._available(worker):
                        raise RuntimeError('GPU worker 正在执行任务或暂不可用')
                for worker in workers.values():
                    WorkerClient(worker).free_memory()
        except TimeoutError as error:
            raise RuntimeError('当前有任务正在生成，请等待任务完成') from error
        return {'ok': True, 'message': f'已请求 {len(workers)} 张 GPU 释放缓存'}

    @contextmanager
    def lease(self, waiting, check, *, timeout=6 * 3600, qwen=False):
        deadline = time.monotonic() + timeout
        notified = False
        count = len(self.devices)
        while time.monotonic() < deadline:
            check()
            with self._claim_lock:
                workers = self._workers()
                picked = None
                for offset in range(count):
                    position = (self._turn + offset) % count
                    device = self.devices[position]
                    worker = workers.get(device['uuid'])
                    if not worker or (qwen and qwen_profile(device) != qwen_profile(self.devices[0])):
                        continue
                    lock = self._lock(worker)
                    try:
                        lock.__enter__()
                    except TimeoutError:
                        continue
                    try:
                        if self._available(worker):
                            picked = worker, lock, device
                            self._turn = (position + 1) % count
                            break
                    finally:
                        if picked is None:
                            lock.__exit__(None, None, None)
            if picked:
                worker, lock, device = picked
                try:
                    check()
                    yield WorkerClient(worker), self._directory(worker), device
                    return
                finally:
                    lock.__exit__(None, None, None)
            if not notified:
                waiting()
                notified = True
            time.sleep(.2)
        raise TimeoutError('等待空闲 GPU 超时')
