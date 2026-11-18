"""真实进程验收：旧版直升必须退出后台，不能只覆盖磁盘文件。"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

import psutil
import pytest

from app.service_process import stop_for_upgrade

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/installer/close-workbench.ps1'
INSPECTOR = ROOT / 'app/service_process.py'
pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows升级事务')


@pytest.fixture
def deployment(tmp_path):
    root = tmp_path / '旧版 中文目录'
    (root / 'app').mkdir(parents=True)
    (root / 'app/__init__.py').touch()
    (root / 'app/server.py').write_text('import time; time.sleep(120)')
    (root / 'vendor/ComfyUI').mkdir(parents=True)
    (root / 'vendor/ComfyUI/main.py').write_text('import time; time.sleep(120)')
    # 复用当前依赖环境，不复制大型 Python。此路径与安装器候选路径完全相同。
    subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(root / '.venv'), sys.prefix],
                   check=True, capture_output=True)
    for name in ('config/settings.json', 'outputs/clone/source.mp4', 'models/keep.bin'):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'USER DATA')
    return root


def start(args, cwd):
    return subprocess.Popen([sys.executable, *args], cwd=cwd, creationflags=subprocess.CREATE_NO_WINDOW,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cleanup(processes):
    for process in processes:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)


def close(root, inspector=INSPECTOR):
    return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                           '-File', str(SCRIPT), '-InstallRoot', str(root), '-ServiceInspector', str(inspector),
                           '-GraceSeconds', '0'], capture_output=True, timeout=45, check=False)


def test_stops_orphan_web_comfy_and_children_but_keeps_other_project(deployment, tmp_path):
    root = deployment
    foreign = tmp_path / '旧版 中文目录-other'
    shutil.copytree(root / 'app', foreign / 'app')
    child_pid = root / 'child.txt'
    (root / 'app/server.py').write_text(
        'import subprocess,sys,pathlib,time\n'
        'p=subprocess.Popen([sys.executable,"-c","import time; time.sleep(120)"])\n'
        f'pathlib.Path({str(child_pid)!r}).write_text(str(p.pid))\n'
        'time.sleep(120)\n', encoding='utf-8')
    (foreign / 'app/server.py').write_text('import time; time.sleep(120)')
    processes = [start(['-m', 'app.server'], root), start(['main.py'], root / 'vendor/ComfyUI'),
                 start(['-m', 'app.server'], foreign), start(['-c', 'import time; time.sleep(120)', '-m', 'app.server'], root)]
    child = None
    try:
        deadline = time.monotonic() + 10
        while not child_pid.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        child = psutil.Process(int(child_pid.read_text()))
        result = close(root)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        assert processes[0].poll() is not None and processes[1].poll() is not None
        assert not child.is_running()
        assert processes[2].poll() is None and processes[3].poll() is None
        report = json.loads((root / 'logs/upgrade-services.json').read_text(encoding='utf-8-sig'))
        assert child.pid in report['stopped'] and not report['remaining']
        for name in ('config/settings.json', 'outputs/clone/source.mp4', 'models/keep.bin'):
            assert (root / name).read_bytes() == b'USER DATA'
    finally:
        cleanup(processes)
        if child and child.is_running():
            child.kill()


def test_overwrite_restarts_with_new_code_and_releases_old_port(deployment):
    root = deployment
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    source = root / 'app/server.py'
    template = '''from http.server import BaseHTTPRequestHandler,HTTPServer
VERSION={version!r}
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  self.send_response(200);self.end_headers();self.wfile.write(VERSION.encode())
HTTPServer(("127.0.0.1",{port}),Handler).serve_forever()
'''
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def version():
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with client.open(f'http://127.0.0.1:{port}', timeout=.5) as response:
                    return response.read().decode()
            except OSError:
                time.sleep(.05)
        pytest.fail('隔离后台没有启动')

    source.write_text(template.format(version='old', port=port))
    old = start(['-m', 'app.server'], root)
    new = None
    try:
        assert version() == 'old'
        # 覆盖磁盘不会更新已经import的模块，重现新文件/旧内存混用。
        source.write_text(template.format(version='new release', port=port))
        assert version() == 'old'
        result = close(root)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        assert old.poll() is not None
        new = start(['-m', 'app.server'], root)
        assert version() == 'new release'
    finally:
        cleanup([old, *([new] if new else [])])


def test_failed_inspection_blocks_upgrade(deployment, tmp_path):
    broken = tmp_path / 'broken.py'
    broken.write_text('raise RuntimeError("inspection failed")')
    result = close(deployment, broken)
    assert result.returncode != 0
    assert not (deployment / 'logs/upgrade-services.json').exists()


def test_system_python_without_bundled_runtime_is_stopped(deployment):
    # 模拟极早的开发/节点安装只使用系统环境，没有本地Python目录。
    (deployment / '.venv').rmdir()
    process = start(['-m', 'app.server'], deployment)
    try:
        time.sleep(.2)
        result = close(deployment)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        assert process.poll() is not None
    finally:
        cleanup([process])


def test_stop_denied_is_an_error_and_does_not_claim_success(deployment):
    service = Mock(pid=987654)
    service.children.return_value = []
    service.terminate.side_effect = psutil.AccessDenied(service.pid)
    with patch('app.service_process._upgrade_services', return_value=[service]), \
            pytest.raises(RuntimeError, match='升级已停止'):
        stop_for_upgrade(deployment)


def test_pure_client_without_python_can_upgrade(tmp_path):
    root = tmp_path / 'pure client'
    root.mkdir()
    (root / 'MiniMax-H3-Workbench.exe').write_bytes(b'fixture')
    result = close(root)
    assert result.returncode == 0, result.stderr.decode(errors='replace')


def test_first_install_does_not_require_runtime_or_inspect_unrelated_service(tmp_path):
    target = tmp_path / 'brand new install'
    foreign = tmp_path / 'existing other install'
    (foreign / 'app').mkdir(parents=True)
    (foreign / 'app/__init__.py').touch()
    (foreign / 'app/server.py').write_text('import time; time.sleep(120)')
    process = start(['-m', 'app.server'], foreign)
    try:
        result = close(target)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        assert process.poll() is None
    finally:
        cleanup([process])


def test_only_target_desktop_closes_even_when_other_install_has_same_name(tmp_path):
    code = tmp_path / 'fixture.cs'
    code.write_text('class Fixture { static void Main() { System.Threading.Thread.Sleep(120000); } }')
    binary = tmp_path / 'fixture.exe'
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(compiler), '/nologo', '/target:winexe', '/out:' + str(binary), str(code)],
                   check=True, capture_output=True)
    roots = [tmp_path / 'target', tmp_path / 'target-other']
    processes = []
    try:
        for root in roots:
            root.mkdir()
            exe = root / 'MiniMax-H3-Workbench.exe'
            shutil.copyfile(binary, exe)
            processes.append(subprocess.Popen([str(exe)], creationflags=subprocess.CREATE_NO_WINDOW))
        result = close(roots[0])
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        assert processes[0].poll() is not None
        assert processes[1].poll() is None
    finally:
        cleanup(processes)


def test_startup_embedded_recovery_stops_legacy_once_and_keeps_current_service(deployment, tmp_path):
    rustc = Path.home() / '.cargo/bin/rustc.exe'
    if not rustc.is_file():
        pytest.skip('Rust编译器不可用')
    native = ROOT / 'desktop-workbench/src-tauri/src'
    modules = ('service_control', 'service_upgrade')
    harness = tmp_path / 'recovery.rs'
    declarations = ''.join(f'#[path = {json.dumps((native / (name + ".rs")).as_posix(), ensure_ascii=False)}] mod {name};\n'
                           for name in modules)
    harness.write_text(declarations +
                       'fn main() { let args:Vec<String>=std::env::args().collect(); '
                       'println!("{}",service_upgrade::recover(std::path::Path::new(&args[1]), &args[2]).unwrap()); }',
                       encoding='utf-8')
    binary = tmp_path / 'recovery.exe'
    subprocess.run([str(rustc), '--edition=2021', str(harness), '-o', str(binary)], capture_output=True, check=True)
    runtime = deployment / 'runtime/python'
    runtime.parent.mkdir()
    subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(runtime), str(Path(sys.executable).parent)],
                   check=True, capture_output=True)
    assert (runtime / 'python.exe').is_file()
    old = start(['-m', 'app.server'], deployment)
    current = None
    try:
        # 安装目录故意缺少新CLI，启动恢复必须使用EXE内嵌工具。
        (deployment / 'app/service_process.py').write_text('raise RuntimeError("legacy inspector")')
        time.sleep(.2)
        repaired = subprocess.run([str(binary), str(deployment), '0.4.159'], capture_output=True, check=True, timeout=40)
        assert repaired.stdout.strip() == b'true'
        assert old.poll() is not None
        assert (deployment / 'config/service-upgrade-version.txt').read_text() == '0.4.159'
        current = start(['-m', 'app.server'], deployment)
        reused = subprocess.run([str(binary), str(deployment), '0.4.159'], capture_output=True, check=True, timeout=10)
        assert reused.stdout.strip() == b'false'
        assert current.poll() is None
    finally:
        cleanup([old, *([current] if current else [])])
