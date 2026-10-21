"""完整环境安装的失败门禁、真实子进程启动与资源修复回归。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import socket
import subprocess
import sys
import zipfile

import pytest

from tests import test_lightweight_launcher as native_contracts
from tests.test_lightweight_launcher import (
    CSC,
    ROOT,
    asset,
    invoke,
    server,
    write,
)

engine = native_contracts.engine


@pytest.fixture
def helper():
    path = ROOT / 'scripts/installer/launcher/repair_environment.py'
    spec = importlib.util.spec_from_file_location('full_environment_helper', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('missing', [False, True])
def test_backend_startup_is_real_and_owned_process_is_closed(helper, tmp_path, missing):
    comfy = tmp_path / 'vendor/ComfyUI'
    comfy.mkdir(parents=True)
    script = tmp_path / 'backend.py'
    script.write_text('''
import sys,json
from pathlib import Path
from http.server import BaseHTTPRequestHandler,HTTPServer
port=int(sys.argv[1]);Path(sys.argv[2]).write_text(str(port))
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  data=json.dumps({'TestNode':{'input':{}}}).encode();self.send_response(200);self.end_headers();self.wfile.write(data)
 def log_message(self,*args):pass
HTTPServer(('127.0.0.1',port),Handler).serve_forever()
''', encoding='utf-8')
    args = [sys.executable, str(script), '{port}', str(tmp_path / 'port.txt')]
    if missing:
        with pytest.raises(RuntimeError, match='节点注册不完整'):
            helper.backend_smoke(tmp_path, set(), command=args, required_nodes={'MissingNode'}, timeout=10)
    else:
        result = helper.backend_smoke(tmp_path, set(), command=args, required_nodes={'TestNode'}, timeout=10)
        assert result['nodes'] == ['TestNode']
    port = int((tmp_path / 'port.txt').read_text())
    with socket.socket() as connection:
        assert connection.connect_ex(('127.0.0.1', port)) != 0
    assert not (tmp_path / 'outputs/launcher/readiness.json').exists()


def test_zip_file_integrity_cannot_be_replaced_by_ready_marker(helper, tmp_path):
    archive = tmp_path / 'files.zip'
    target = tmp_path / 'installed'
    target.mkdir()
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('engine.dll', b'verified-engine')
    (target / 'engine.dll').write_bytes(b'verified-engine')
    (target / 'ready.json').write_text('{"ready":true}', encoding='utf-8')
    assert helper.verify_archive(archive, target)
    (target / 'engine.dll').write_bytes(b'x' * len(b'verified-engine'))
    assert not helper.verify_archive(archive, target)


def test_extra_environment_is_persistent_and_repairable(helper, tmp_path, monkeypatch):
    archive = tmp_path / 'environment.zip'
    data = b'VERSION = 1\n'
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('python/full_test_dependency.py', data)
    payload = archive.read_bytes()
    monkeypatch.setattr(sys, 'path', list(sys.path))
    with server(payload) as (url, calls):
        spec = asset(url + '/ok', payload, 'environment.zip')
        spec['files'] = {'python/full_test_dependency.py': hashlib.sha256(data).hexdigest()}
        resources = {'schema': 2, 'support': {'launcher': {'version': 'test-1', 'archive': spec}}}
        root = tmp_path / 'customer'
        result = helper.extra_environment(root, resources, True)
        assert (result / 'full_test_dependency.py').read_bytes() == data
        pointer = root / 'runtime/python/Lib/site-packages/minimax_full_environment.pth'
        assert 'launcher-python' in pointer.read_text(encoding='utf-8')
        assert helper.extra_environment(root, resources, False) == result
        pointer.write_text('damaged', encoding='utf-8')
        with pytest.raises(RuntimeError, match='环境入口缺失'):
            helper.extra_environment(root, resources, False)
        helper.extra_environment(root, resources, True)
        assert len(calls) == 1


def test_model_hash_alone_does_not_allow_invalid_gguf(helper, tmp_path):
    path = tmp_path / 'model.gguf'
    path.write_bytes(b'WRONG-FORMAT')
    spec = {'feature': 'image', 'path': 'model.gguf', 'size': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    with pytest.raises(RuntimeError, match='GGUF 模型格式无效'):
        helper.verify_models(tmp_path, {'models': [spec]}, {'image'})


def test_full_native_install_cannot_finish_before_verification(engine, tmp_path):
    # 合成安装包及解释器只用于隔离测试；模型下载、native 流程、完成凭据均走实际引擎。
    setup_source = tmp_path / 'setup.cs'
    setup_source.write_text('''
using System;using System.IO;using System.Linq;
class Setup {static void Main(string[] a) {
 if(a.Length==0)return;
 string r=a.First(x=>x.StartsWith("/DIR=")).Substring(5);Directory.CreateDirectory(Path.Combine(r,"app"));
 File.Copy(System.Reflection.Assembly.GetExecutingAssembly().Location,Path.Combine(r,"MiniMax-H3-Workbench.exe"),true);File.WriteAllText(Path.Combine(r,"app/server.py"),"test-only-source");
}}''', encoding='utf-8')
    setup = tmp_path / 'setup.exe'
    subprocess.run([str(CSC), '/nologo', '/out:' + str(setup), str(setup_source)], capture_output=True, check=True)
    payload = setup.read_bytes()
    root = tmp_path / 'customer'
    python = root / 'runtime/python/python.exe'
    python.parent.mkdir(parents=True)
    fake_source = tmp_path / 'python.cs'
    fake_source.write_text('''
using System;using System.IO;using System.Web.Script.Serialization;
class Python {static int Main(string[] a) {
 string root=a[4];if(a[5]=="verify") {
  if(File.Exists(Path.Combine(root,"fail-verify")))return 7;
  if(!File.Exists(Path.Combine(root,"vendor/ComfyUI/models/test.bin")))return 8;
  File.AppendAllText(Path.Combine(root,"verify-count.txt"),"verified");
  string target=Path.Combine(root,"outputs/launcher/readiness.json");Directory.CreateDirectory(Path.GetDirectoryName(target));
  File.WriteAllText(target,new JavaScriptSerializer().Serialize(new {ready=true,features=a[6].Split(',')}));
 }return 0;
}}''', encoding='utf-8')
    subprocess.run([str(CSC), '/nologo', '/reference:System.Web.Extensions.dll', '/out:' + str(python), str(fake_source)], capture_output=True, check=True)
    (root / 'fail-verify').write_bytes(b'1')
    with server(payload) as (url, _):
        download = asset(url + '/ok', payload, 'test.bin')
        model = {'path': 'vendor/ComfyUI/models/test.bin', 'feature': 'h3', 'size': len(payload), 'sha256': download['sha256'], 'parts': [download]}
        manifest = {'version': '0.4.146', 'runtimeVersion': '0.4.66', 'application': asset(url + '/ok', payload, 'setup.exe'), 'runtime': [], 'models': [model]}
        config = write(tmp_path / 'manifest.json', manifest)
        invoke(engine, 'maintain-full', root, tmp_path / 'cache', config, success=False)
        assert not (root / 'outputs/launcher/state.json').exists()
        assert not (root / 'outputs/launcher/readiness.json').exists()
        (root / 'fail-verify').unlink()
        invoke(engine, 'maintain-full', root, tmp_path / 'cache', config)
        state = json.loads((root / 'outputs/launcher/state.json').read_text())
        assert state['ready'] is True and state['selectionVersion'] == 2
        assert set(state['features']) == {'h3', 'reference', 'image', 'clone', 'background'}
        assert (root / 'vendor/ComfyUI/models/test.bin').read_bytes() == payload
        proof = (root / 'outputs/launcher/readiness.json').read_bytes()
        invoke(engine, 'maintain-daily', root, tmp_path / 'cache', config)
        assert (root / 'outputs/launcher/readiness.json').read_bytes() == proof
        assert (root / 'verify-count.txt').read_text() == 'verified'
