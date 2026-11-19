"""使用回环 HTTP 进程验证真实 Linux 启动器、UUID 绑定和单进程恢复。"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from contextlib import ExitStack
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1]


def ports(count):
    with socket.socket() as first:
        first.bind(('127.0.0.1', 0))
        for base in range(18199, 18499, count):
            try:
                with ExitStack() as stack:
                    for port in range(base, base+count-1):
                        listener=stack.enter_context(socket.socket())
                        listener.bind(('127.0.0.1',port))
                    return first.getsockname()[1], base
            except OSError:
                continue
    raise RuntimeError('缺少可供测试的连续回环端口')


@unittest.skipUnless(sys.platform == 'linux', '需要 Linux 进程和信号语义')
class LinuxGpuLauncher(unittest.TestCase):
    def test_launches_and_restarts_only_one_worker(self):
        primary, secondary = ports(2)
        with tempfile.TemporaryDirectory(prefix='minimax-gpu-fixture-') as directory:
            self.exercise(Path(directory), primary, secondary, 2)

    def test_four_a100_workers_accept_four_concurrent_leases(self):
        primary, secondary = ports(4)
        with tempfile.TemporaryDirectory(prefix='minimax-a100-fixture-') as directory:
            self.exercise(Path(directory), primary, secondary, 4)

    def exercise(self, root, primary, secondary, count):
        deploy = root/'deployment'
        comfy = root/'comfy'
        for directory in (deploy, comfy, root/'logs'):
            directory.mkdir()
        source_deployment = SOURCE/'deployment'
        if not source_deployment.is_dir():
            source_deployment = SOURCE/'deploy/compute-node/runtime'
        shutil.copy2(source_deployment/'run_service.py', deploy/'run_service.py')
        for name in ('app', 'comfy_extensions'):
            shutil.copytree(SOURCE/name, root/name, ignore=shutil.ignore_patterns('__pycache__'))
        node_env={
            'MINIMAX_COMFY_DIR': str(comfy), 'MINIMAX_COMFY_PYTHON': sys.executable,
            'MINIMAX_COMFY_PORT': str(primary), 'MINIMAX_GPU_WORKER_PORT_BASE': str(secondary),
            'MINIMAX_COMFY_OUTPUT_DIR': str(comfy/'output'), 'MINIMAX_MANAGED_NODE': '1',
        }
        (deploy/'node-env.json').write_text(json.dumps(node_env))
        (deploy/'gpu_runtime.py').write_text(
            'import sys\n'
            'def comfy_args(*args): return []\n'
            'def ensure_runtime(*args, **kwargs): return {"ready":True,"python":sys.executable}\n'
            'ensure_worker_runtime = ensure_runtime\n',
        )
        nvidia = root/'nvidia-smi'
        uuids=[f'GPU-test-{index}' for index in range(count)]
        rows=[f'{index},{uuid},NVIDIA A100-SXM4-40GB,40960,8.0,580.65.06'
              for index,uuid in enumerate(uuids)]
        nvidia.write_text('#!/bin/sh\nprintf "%s\\n" '+' '.join(f"'{row}'" for row in rows)+'\n')
        nvidia.chmod(0o700)
        (comfy/'main.py').write_text(
            'import argparse,json,os\n'
            'from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer\n'
            'parser=argparse.ArgumentParser()\n'
            'for key in ("port","input-directory","output-directory","temp-directory","user-directory"):\n'
            ' parser.add_argument("--"+key)\n'
            'args,_=parser.parse_known_args()\n'
            'class Handler(BaseHTTPRequestHandler):\n'
            ' def do_GET(self):\n'
            '  identity={"pid":os.getpid(),"gpu":os.environ["CUDA_VISIBLE_DEVICES"],**vars(args)}\n'
            '  payload=json.dumps({"queue_running":[],"queue_pending":[]} if self.path=="/queue" else identity).encode()\n'
            '  self.send_response(200);self.send_header("Content-Length",str(len(payload)));self.end_headers();self.wfile.write(payload)\n'
            'ThreadingHTTPServer(("127.0.0.1",int(args.port)),Handler).serve_forever()\n',
        )
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith('MINIMAX_') and key not in {'CUDA_VISIBLE_DEVICES', 'PYTHONPATH'}}
        environment['PATH'] = str(root) + os.pathsep + environment['PATH']
        logs = root/'launcher.log'
        with logs.open('wb') as stream:
            parent = subprocess.Popen([sys.executable, str(deploy/'run_service.py'), 'comfy'],
                                      env=environment, stdout=stream, stderr=subprocess.STDOUT)
        path = root/'outputs/runtime/gpu-workers.json'

        def wait_ready(previous=None):
            deadline = time.monotonic()+25
            while parent.poll() is None and time.monotonic()<deadline:
                try:
                    workers = json.loads(path.read_text())['workers']
                    if len(workers)==count and all(worker['ready'] for worker in workers) and workers[1]['pid'] != previous:
                        return workers
                except (OSError, ValueError):
                    pass
                time.sleep(.2)
            self.fail(logs.read_text()+'\n'+ '\n'.join(p.read_text() for p in (root/'logs').glob('*.log')))

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            initial = wait_ready()
            endpoints = []
            for port in [primary,*range(secondary,secondary+count-1)]:
                with opener.open(f'http://127.0.0.1:{port}/', timeout=2) as response:
                    endpoints.append(json.load(response))
            self.assertEqual([row['gpu'] for row in endpoints], uuids)
            self.assertEqual(endpoints[0]['input_directory'], endpoints[1]['input_directory'])
            self.assertNotEqual(endpoints[0]['output_directory'], endpoints[1]['output_directory'])
            self.assertIn(uuids[1], endpoints[1]['temp_directory'])
            self.assertIn(uuids[1], endpoints[1]['user_directory'])
            subprocess.run([sys.executable,'-c',"""
from contextlib import ExitStack
from pathlib import Path
from app.gpu_pool import GpuPool
from app.qwen_node_profile import visible_gpus
pool=GpuPool(Path.cwd(),Path.cwd()/'outputs',visible_gpus())
with ExitStack() as stack:
    leases=[stack.enter_context(pool.lease(lambda: None,lambda: None,timeout=2))
            for _ in pool.devices]
    assert len({d['uuid'] for _,_,d in leases}) == len(pool.devices)
    try:
        with pool.lease(lambda: None,lambda: None,timeout=.3):
            raise AssertionError('满载时获取了多余租约')
    except TimeoutError:
        pass
with pool.lease(lambda: None,lambda: None,timeout=2):
    pass
"""], cwd=root, env={**environment,**node_env},check=True,timeout=15)
            os.kill(initial[1]['pid'], 15)
            recovered = wait_ready(initial[1]['pid'])
            self.assertEqual([row['pid'] for row in recovered if row['uuid']!=uuids[1]],
                             [row['pid'] for row in initial if row['uuid']!=uuids[1]])
            self.assertNotEqual(recovered[1]['pid'], initial[1]['pid'])
        finally:
            if parent.poll() is None:
                parent.terminate()
            parent.wait(timeout=15)
        self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
