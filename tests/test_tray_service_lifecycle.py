"""用独立目录中的真实 Web/子进程验证托盘共用停止工具，不操作用户后台。"""
import json
import os
import subprocess
import sys
from pathlib import Path

import psutil

from app.service_process import inspect_service

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def launch(root, fake=False):
    root.mkdir(parents=True, exist_ok=True)
    (root/'app').mkdir(exist_ok=True)
    (root/'app/__init__.py').write_text('')
    code = """import socket,time,subprocess,sys,os,json
s=socket.socket();s.bind(('127.0.0.1',0));s.listen()
worker=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])
print(json.dumps({'pid':os.getpid(),'worker':worker.pid,'port':s.getsockname()[1]}),flush=True)
time.sleep(60)
"""
    (root/'app/server.py').write_text(code)
    args = [sys.executable, '-u', '-c', code, 'app.server'] if fake else [sys.executable, '-u', '-m', 'app.server']
    process = subprocess.Popen(args, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, creationflags=NO_WINDOW)
    info = json.loads(process.stdout.readline())
    return process, info


def cleanup(process, info):
    # 只清理测试创建且保留了创建时间的独立进程树。
    for pid in [info['worker'], info['pid'], process.pid]:
        try:
            target = psutil.Process(pid)
            target.terminate()
            target.wait(timeout=5)
        except psutil.NoSuchProcess:
            pass
    process.wait(timeout=5)


def command(*args):
    result = subprocess.run([sys.executable, '-I', str(ROOT/'app/service_process.py'), *map(str,args)],
                            capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_stops_owned_service_and_workers_preserves_other_project_and_fake_entrypoint(tmp_path):
    owned, info = launch(tmp_path/'owned')
    foreign, other = launch(tmp_path/'other')
    fake, fake_info = launch(tmp_path/'owned', fake=True)
    try:
        assert inspect_service(info['pid'], tmp_path/'owned')
        assert not inspect_service(fake_info['pid'], tmp_path/'owned')
        assert info['pid'] in command('--listening', info['port'])['pids']
        result = command('--stop-services', tmp_path/'owned')
        assert result['remaining'] == []
        assert {info['pid'], info['worker']} <= set(result['stopped'])
        assert command('--listening', info['port'])['pids'] == []
        assert psutil.pid_exists(other['pid']) and psutil.pid_exists(other['worker'])
        assert psutil.pid_exists(fake_info['pid']) and psutil.pid_exists(fake_info['worker'])
        assert command('--stop-services', tmp_path/'owned')['stopped'] == []
    finally:
        cleanup(owned, info)
        cleanup(foreign, other)
        cleanup(fake, fake_info)
