"""真实编译原生维护引擎；本地 HTTP 故障注入，全部写入 pytest 临时目录。"""
from __future__ import annotations

import hashlib
import json
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts/installer/launcher"
CSC = Path("C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe")
DATA = bytes(range(256)) * 4096


@pytest.fixture(scope="session")
def engine(tmp_path_factory):
    if not CSC.exists():
        pytest.skip("需要 Windows .NET Framework 编译器")
    output = tmp_path_factory.mktemp("native-launcher") / "harness.exe"
    command = [str(CSC), "/nologo", "/target:exe", "/platform:x64", "/main:MiniMaxBootstrap.TestHarness", "/out:" + str(output)]
    command += ["/resource:" + str(SOURCE / "repair_environment.py") + ",repair_environment.py"]
    command += ["/reference:" + name + ".dll" for name in ("System.Windows.Forms", "System.Drawing", "System.Web.Extensions", "System.Management")]
    command += [str(SOURCE / name) for name in ("Engine.cs", "TestHarness.cs")]
    subprocess.run(command, capture_output=True, check=True)
    return output


def invoke(engine, *args, success=True):
    result = subprocess.run([str(engine), *map(str, args)], capture_output=True, timeout=35, check=False)
    if success:
        assert result.returncode == 0, result.stdout + result.stderr
    else:
        assert result.returncode != 0, result.stdout
    return result


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def asset(url, data=DATA, name="test.bin"):
    return {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "urls": [url]}


def cached(cache, spec, part=False):
    return cache / spec["sha256"] / (spec["name"] + (".part" if part else ""))


@contextmanager
def server(payload=DATA):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            calls.append((self.path, self.headers.get("Range")))
            if self.path == "/missing":
                self.send_error(404)
                return
            offset = int(self.headers.get("Range", "bytes=0-").split("=")[1].split("-")[0])
            content = b"x" * len(payload) if self.path == "/corrupt" else payload
            ranged = "Range" in self.headers and self.path != "/ignore"
            self.send_response(206 if ranged and self.path != '/range200' else 200)
            if ranged:
                start = offset + 1 if self.path == "/bad-range" else offset
                self.send_header("Content-Range", f"bytes {start}-{len(content)-1}/{len(content)}")
            else:
                offset = 0
            self.send_header("Content-Length", str(len(content) - offset))
            self.end_headers()
            self.wfile.write(content[offset:])

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{http.server_port}", calls
    finally:
        http.shutdown()
        thread.join()
        http.server_close()


@pytest.mark.parametrize("endpoint", ["/ok", "/ignore", "/range200"])
def test_resume_or_server_ignores_range(engine, tmp_path, endpoint):
    with server() as (url, calls):
        spec = asset(url + endpoint)
        partial = cached(tmp_path / "cache", spec, True)
        partial.parent.mkdir(parents=True)
        partial.write_bytes(DATA[:19341])
        invoke(engine, "download", tmp_path / "cache", write(tmp_path / "asset.json", spec))
        assert cached(tmp_path / "cache", spec).read_bytes() == DATA
        assert calls[0][1] == "bytes=19341-"


def test_wrong_range_falls_back_without_appending(engine, tmp_path):
    with server() as (url, calls):
        spec = asset(url + "/bad-range")
        spec["urls"].append(url + "/ok")
        part = cached(tmp_path / "cache", spec, True)
        part.parent.mkdir(parents=True)
        part.write_bytes(DATA[:9999])
        invoke(engine, "download", tmp_path / "cache", write(tmp_path / "asset.json", spec))
        assert cached(tmp_path / "cache", spec).read_bytes() == DATA
        assert calls[-1] == ("/ok", "bytes=9999-")


def test_corrupt_download_changes_source_and_reuses_verified_cache(engine, tmp_path):
    with server() as (url, calls):
        spec = asset(url + "/corrupt")
        spec["urls"].append(url + "/ok")
        config = write(tmp_path / "asset.json", spec)
        invoke(engine, "download", tmp_path / "cache", config)
        assert cached(tmp_path / "cache", spec).read_bytes() == DATA
        count = len(calls)
        invoke(engine, "download", tmp_path / "cache", config)
        assert len(calls) == count


def test_complete_partial_promoted_without_request(engine, tmp_path):
    with server() as (url, calls):
        spec = asset(url + "/ok")
        partial = cached(tmp_path / "cache", spec, True)
        partial.parent.mkdir(parents=True)
        partial.write_bytes(DATA)
        invoke(engine, "download", tmp_path / "cache", write(tmp_path / "asset.json", spec))
        assert cached(tmp_path / "cache", spec).read_bytes() == DATA
        assert calls == []


def test_model_join_replaces_only_after_final_hash(engine, tmp_path):
    with server() as (url, _):
        root = tmp_path / "root"
        target = root / "vendor/ComfyUI/models/test.bin"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"original")
        model = {"path": "vendor/ComfyUI/models/test.bin", "size": 2 * len(DATA),
                 "sha256": hashlib.sha256(DATA + DATA).hexdigest(),
                 "parts": [asset(url + "/ok", name="one.bin"), asset(url + "/ok", name="two.bin")]}
        config = write(tmp_path / "model.json", model)
        model["sha256"] = "0" * 64
        invoke(engine, "model", root, tmp_path / "cache", write(config, model), success=False)
        assert target.read_bytes() == b"original"
        model["sha256"] = hashlib.sha256(DATA + DATA).hexdigest()
        invoke(engine, "model", root, tmp_path / "cache", write(config, model))
        assert target.read_bytes() == DATA + DATA
        assert not list((tmp_path / "cache").rglob("*.bin"))


@pytest.mark.parametrize("path", ["../outside", "app/../../outside", "C:/outside", "/outside", "app/file:stream", "app/./file", "app/folder./file"])
def test_rejects_escaping_paths(engine, tmp_path, path):
    invoke(engine, "safe", tmp_path, path, success=False)


def test_directory_junction_rejected(engine, tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "redirect"), str(outside)], capture_output=True, check=True)
    invoke(engine, "safe", root, "redirect/secret", success=False)


def test_same_directory_mutual_exclusion(engine, tmp_path):
    invoke(engine, "lock", tmp_path, success=False)


def test_existing_native_model_is_reused_without_reading_hash(engine, tmp_path):
    root = tmp_path / 'customer'
    target = root / 'vendor/ComfyUI/models/model.safetensors'
    target.parent.mkdir(parents=True)
    target.write_bytes(DATA)
    model = {'path': 'vendor/ComfyUI/models/model.safetensors', 'size': len(DATA),
             'sha256': '0' * 64, 'parts': []}
    invoke(engine, 'model', root, tmp_path / 'cache', write(tmp_path / 'model.json', model))
    assert target.read_bytes() == DATA


@pytest.mark.parametrize('wrong_hash', [False, True])
def test_bundled_application_installs_without_remote_download(engine, tmp_path, wrong_hash):
    source = tmp_path / 'setup.cs'
    source.write_text('''using System;using System.IO;using System.Linq;
class Setup {static void Main(string[] a) {string r=a.First(x=>x.StartsWith("/DIR=")).Substring(5);
Directory.CreateDirectory(Path.Combine(r,"app"));File.WriteAllText(Path.Combine(r,"app/server.py"),"bundled-source");
File.Copy(System.Reflection.Assembly.GetExecutingAssembly().Location,Path.Combine(r,"MiniMax-H3-Workbench.exe"),true);}}''', encoding='utf-8')
    setup = tmp_path / 'setup.exe'
    subprocess.run([str(CSC), '/nologo', '/out:' + str(setup), str(source)], check=True, capture_output=True)
    bundled = tmp_path / 'bundled-harness.exe'
    subprocess.run([str(CSC), '/nologo', '/platform:x64', '/main:MiniMaxBootstrap.TestHarness', '/out:' + str(bundled),
                    '/resource:' + str(setup) + ',application.exe',
                    '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
                    '/reference:System.Web.Extensions.dll', '/reference:System.Management.dll',
                    str(SOURCE / 'Engine.cs'), str(SOURCE / 'TestHarness.cs')], check=True, capture_output=True)
    spec = asset('https://modelscope.cn/unpublished/no-network.exe', setup.read_bytes(), 'setup.exe')
    if wrong_hash:
        spec['sha256'] = '0' * 64
    manifest = {'version': '0.4.153', 'application': spec, 'applicationEmbedded': True, 'runtime': [], 'models': []}
    root = tmp_path / 'customer'
    invoke(bundled, 'maintain', root, tmp_path / 'cache', write(tmp_path / 'manifest.json', manifest), success=not wrong_hash)
    assert (root / 'outputs/launcher/state.json').exists() is not wrong_hash
    if not wrong_hash:
        assert (root / 'app/server.py').read_text() == 'bundled-source'


def test_failed_cloud_install_never_records_success(engine, tmp_path):
    # 已验证的下载也可能不是可执行安装包；必须失败，不能登记完成或启动。
    with server() as (url, _):
        root = tmp_path / "install"
        spec = asset(url + "/ok", name="not-an-installer.exe")
        manifest = {"version": "0.4.146", "application": spec, "runtime": [], "models": []}
        invoke(engine, "maintain", root, tmp_path / "cache", write(tmp_path / "manifest.json", manifest), success=False)
        assert not (root / "outputs/launcher/state.json").exists()
        assert not (root / "MiniMax-H3-Launcher.exe").exists()


def minimal_manifest():
    def spec(name):
        return asset("https://modelscope.cn/models/owner/repo/resolve/master/" + name, name=name)
    base = "MiniMax-H3-0.4.66-Runtime-Setup"
    return {"schema": 1, "version": "0.4.146", "runtimeVersion": "0.4.66", "application": spec("app.exe"),
            "runtime": [spec(base + extension) for extension in (".exe", "-1.bin", "-2.bin", "-3.bin")],
            "prerequisites": [spec(name) for name in ("VC_redist.x64.exe", "MicrosoftEdgeWebview2Setup.exe")], "models": []}


def test_complete_catalog_passes_native_download_domain_rules(engine, tmp_path, monkeypatch):
    from scripts.installer import build_lightweight_launcher as builder
    monkeypatch.syspath_prepend(str(ROOT / 'scripts/installer'))
    manifest = builder.full_catalog(minimal_manifest(), ROOT)
    invoke(engine, 'validate', write(tmp_path / 'manifest.json', manifest))


@pytest.mark.parametrize("mutation", ["missing-volume", "duplicate-volume", "untrusted-host", "missing-system-runtime", "invalid-hash"])
def test_invalid_manifest_rejected_before_network(engine, tmp_path, mutation):
    manifest = minimal_manifest()
    if mutation == "missing-volume":
        manifest["runtime"].pop()
    elif mutation == "duplicate-volume":
        manifest["runtime"][-1] = manifest["runtime"][0]
    elif mutation == "untrusted-host":
        manifest["application"]["urls"] = ["https://example.com/program.exe"]
    elif mutation == "missing-system-runtime":
        manifest["prerequisites"].pop()
    else:
        manifest["application"]["sha256"] = "invalid"
    invoke(engine, "validate", write(tmp_path / "manifest.json", manifest), success=False)


def test_broken_python_executable_is_reported_repairable(engine, tmp_path):
    root = tmp_path / "install"
    python = root / "runtime/python/python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"corrupted-interpreter")
    manifest = minimal_manifest()
    result = invoke(engine, "inspect", root, tmp_path / "cache", write(tmp_path / "manifest.json", manifest))
    inspection = json.loads(result.stdout.splitlines()[-1])
    assert inspection["runtime"] is True
    assert python.read_bytes() == b"corrupted-interpreter"


def test_cloud_install_repair_and_healthy_reuse_preserve_user_data(engine, tmp_path):
    # 实际运行合成安装包，完成全流程和故障恢复；不写桌面／注册表，也不触碰本机工作台。
    source = tmp_path / "InstallerStub.cs"
    source.write_text(r'''
using System; using System.IO; using System.Linq;
class InstallerStub {
  static int Main(string[] args) {
    string root=args.First(a=>a.StartsWith("/DIR=")).Substring(5);
    Directory.CreateDirectory(Path.Combine(root,"app"));
    File.WriteAllText(Path.Combine(root,"MiniMax-H3-Workbench.exe"),"verified-app");
    File.WriteAllText(Path.Combine(root,"app/server.py"),"verified-source");
    string counter=Path.Combine(root,"install-count.txt");
    int count=File.Exists(counter)?Int32.Parse(File.ReadAllText(counter)):0;
    File.WriteAllText(counter,(count+1).ToString());
    return 0;
  }
}''', encoding="utf-8")
    installer = tmp_path / "setup.exe"
    subprocess.run([str(CSC), "/nologo", "/target:exe", "/out:" + str(installer), str(source)], capture_output=True, check=True)
    payload = installer.read_bytes()
    root, cache = tmp_path / "install with spaces", tmp_path / "cache"
    (root / "config").mkdir(parents=True)
    (root / "outputs").mkdir()
    (root / "config/personal.json").write_bytes(b"my-configuration")
    (root / "outputs/movie.mp4").write_bytes(b"my-video")
    with server(payload) as (url, calls):
        manifest = {"version": "0.4.146", "runtimeVersion": "0.4.66", "application": asset(url + "/ok", payload, "setup.exe"), "runtime": [], "models": []}
        config = write(tmp_path / "manifest.json", manifest)
        invoke(engine, "maintain", root, cache, config)
        assert json.loads((root / "outputs/launcher/state.json").read_text())["version"] == "0.4.146"
        assert (root / "install-count.txt").read_text() == "1"
        (root / "app/server.py").write_text("x" * len("verified-source"), encoding="utf-8")
        invoke(engine, "maintain", root, cache, config)
        assert (root / "install-count.txt").read_text() == "1"
        (root / "app/server.py").unlink()
        invoke(engine, "maintain", root, cache, config)
        assert (root / "app/server.py").read_text() == "verified-source"
        assert (root / "install-count.txt").read_text() == "2"
        invoke(engine, "maintain", root, cache, config)
        assert (root / "install-count.txt").read_text() == "2"
        assert len(calls) == 1
        assert (root / "config/personal.json").read_bytes() == b"my-configuration"
        assert (root / "outputs/movie.mp4").read_bytes() == b"my-video"
