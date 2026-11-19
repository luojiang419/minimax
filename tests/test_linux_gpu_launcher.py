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
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1]


def ports():
    with socket.socket() as first, socket.socket() as second:
        for item in (first, second):
            item.bind(('127.0.0.1', 0))
        return first.getsockname()[1], second.getsockname()[1]


@unittest.skipUnless(sys.platform == 'linux', '需要 Linux 进程和信号语义')
class LinuxGpuLauncher(unittest.TestCase):
    def test_launches_and_restarts_only_one_worker(self):
        primary, secondary = ports()
        with tempfile.TemporaryDirectory(prefix='minimax-gpu-fixture-') as directory:
            self.exercise(Path(directory), primary, secondary)

    def exercise(self, root, primary, secondary):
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
        (deploy/'node-env.json').write_text(json.dumps({
            'MINIMAX_COMFY_DIR': str(comfy), 'MINIMAX_COMFY_PYTHON': sys.executable,
            'MINIMAX_COMFY_PORT': str(primary), 'MINIMAX_GPU_WORKER_PORT_BASE': str(secondary),
            'MINIMAX_COMFY_OUTPUT_DIR': str(comfy/'output'), 'MINIMAX_MANAGED_NODE': '1',
        }))
        (deploy/'gpu_runtime.py').write_text(
            'import sys\n'
            'def comfy_args(*args): return []\n'
            'def ensure_runtime(*args, **kwargs): return {"ready":True,"python":sys.executable}\n'
            'ensure_worker_runtime = ensure_runtime\n',
        )
        nvidia = root/'nvidia-smi'
        nvidia.write_text('#!/bin/sh\nprintf "%s\\n" '
                          "'0,GPU-test-first,RTX 5090,32768,12.0,580.65.06' "
                          "'1,GPU-test-second,RTX 4090,24576,8.9,580.65.06'\n")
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
            '  payload=json.dumps({"pid":os.getpid(),"gpu":os.environ["CUDA_VISIBLE_DEVICES"],**vars(args)}).encode()\n'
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
                    if all(worker['ready'] for worker in workers) and workers[1]['pid'] != previous:
                        return workers
                except (OSError, ValueError):
                    pass
                time.sleep(.2)
            self.fail(logs.read_text()+'\n'+ '\n'.join(p.read_text() for p in (root/'logs').glob('*.log')))

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            initial = wait_ready()
            endpoints = []
            for port in (primary, secondary):
                with opener.open(f'http://127.0.0.1:{port}/', timeout=2) as response:
                    endpoints.append(json.load(response))
            self.assertEqual([row['gpu'] for row in endpoints], ['GPU-test-first','GPU-test-second'])
            self.assertEqual(endpoints[0]['input_directory'], endpoints[1]['input_directory'])
            self.assertNotEqual(endpoints[0]['output_directory'], endpoints[1]['output_directory'])
            self.assertIn('GPU-test-second', endpoints[1]['temp_directory'])
            self.assertIn('GPU-test-second', endpoints[1]['user_directory'])
            os.kill(initial[1]['pid'], 15)
            recovered = wait_ready(initial[1]['pid'])
            self.assertEqual(recovered[0]['pid'], initial[0]['pid'])
            self.assertNotEqual(recovered[1]['pid'], initial[1]['pid'])
        finally:
            if parent.poll() is None:
                parent.terminate()
            parent.wait(timeout=15)
        self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
