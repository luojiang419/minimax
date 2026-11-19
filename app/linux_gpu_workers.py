"""Linux Supervisor 下托管每卡 ComfyUI，单个 worker 出错时独立重启。"""
from __future__ import annotations

import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from threading import Event

import psutil

from .gpu_pool import INVENTORY, worker_port
from .linux_updates import write_json


@dataclass
class Child:
    device: dict
    port: int
    process: subprocess.Popen | None = None
    created: float = 0
    retry_at: float = 0
    failures: int = 0

    def ready(self):
        if self.process is None or self.process.poll() is not None:
            return False
        try:
            process = psutil.Process(self.process.pid)
            self.created = process.create_time()
            return any(row.status == psutil.CONN_LISTEN and row.laddr.port == self.port
                       and row.laddr.ip == '127.0.0.1' for row in process.net_connections(kind='tcp'))
        except psutil.Error:
            return False

    def tick(self, root, env):
        uuid = self.device['uuid']
        ready = self.ready()
        if ready:
            self.failures = 0
        elif self.process is not None and self.process.poll() is not None:
            print(f'{uuid} ComfyUI exited ({self.process.returncode})', flush=True)
            self.process = None
            self.failures += 1
            self.retry_at = time.monotonic() + min(120, 5 * 2 ** min(self.failures - 1, 5))
        if self.process is None and time.monotonic() >= self.retry_at:
            environment = {**env, 'CUDA_VISIBLE_DEVICES': uuid}
            with (root / 'logs' / f'comfy-{uuid}.log').open('ab') as output:
                self.process = subprocess.Popen(
                    [sys.executable, str(root / 'deployment/run_service.py'), 'comfy-worker',
                     str(self.port), 'primary' if self.port == worker_port(0) else 'secondary'],
                    env=environment, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                )
        return {'uuid': uuid, 'port': self.port, 'ready': ready,
                'pid': self.process.pid if self.process else None, 'created': self.created}


def supervise(root, environment, devices):
    target = root / INVENTORY
    stop = Event()
    workers = [Child(device, worker_port(position)) for position, device in enumerate(devices)]
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    supervisor = psutil.Process()
    try:
        while not stop.is_set():
            inventory = [worker.tick(root, environment) for worker in workers]
            write_json(target, {'schema': 1, 'pid': supervisor.pid, 'created': supervisor.create_time(),
                                'updated': time.time(), 'workers': inventory})
            stop.wait(1)
    finally:
        processes = [worker.process for worker in workers if worker.process is not None]
        for process in processes:
            if process.poll() is None:
                process.terminate()
        deadline = time.monotonic() + 10
        for process in processes:
            try:
                process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        target.unlink(missing_ok=True)
