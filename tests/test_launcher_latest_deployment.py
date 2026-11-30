"""在线安装器跟随公开更新通道，首次安装与旧目录升级走实际原生引擎。"""
import json
import subprocess

import pytest

from tests import test_lightweight_launcher as native
from tests.test_lightweight_launcher import CSC, asset, cached, invoke, server, write

engine = native.engine


def release(version, payload=b"setup"):
    name = f"MiniMax-H3-Workbench-Setup-{version}.exe"
    spec = asset(f"https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/{version}/{name}", payload, name)
    return {"version": version, "asset": {"name": name, "url": spec["urls"][0], "size": spec["size"], "sha256": spec["sha256"]}}


@pytest.mark.parametrize("previous", [None, "0.4.199", "0.4.200"])
def test_first_install_and_existing_directories_follow_latest(engine, tmp_path, previous):
    root = tmp_path / "用户 安装目录"
    root.mkdir()
    (root / "config.json").write_text("用户原配置", encoding="utf-8")
    if previous:
        state = root / "outputs/launcher/state.json"
        state.parent.mkdir(parents=True)
        write(state, {"version": previous})
    payload = release("0.4.201")
    with server(json.dumps(payload).encode()) as (url, calls):
        manifest = {"version": "0.4.200", "application": asset("https://modelscope.cn/old.exe"), "updateChannel": url + "/latest.json", "models": []}
        result = invoke(engine, "resolve", root, write(tmp_path / "launcher.json", manifest))
    selected = json.loads(result.stdout.decode().splitlines()[-1])
    assert selected["version"] == "0.4.201"
    assert selected["application"]["sha256"] == payload["asset"]["sha256"]
    assert selected["applicationEmbedded"] is False
    assert calls[0][0].startswith("/latest.json?launcher=")
    assert (root / "config.json").read_text(encoding="utf-8") == "用户原配置"


def test_newest_application_is_installed_and_then_updated(engine, tmp_path):
    root = tmp_path / "空目录"
    cache = tmp_path / "cache"
    for version in ("0.4.201", "0.4.202"):
        source = tmp_path / "setup.cs"
        source.write_text('''using System;using System.IO;using System.Linq;
[assembly:System.Reflection.AssemblyFileVersion("%s")]
class Setup {static void Main(string[] a) {
 if(a.Length==0)return;
 string r=a.First(x=>x.StartsWith("/DIR=")).Substring(5);
 Directory.CreateDirectory(Path.Combine(r,"app"));
 File.WriteAllText(Path.Combine(r,"app/server.py"),"%s");
 File.Copy(System.Reflection.Assembly.GetExecutingAssembly().Location,Path.Combine(r,"MiniMax-H3-Workbench.exe"),true);
}}''' % (version, version), encoding="utf-8")
        setup = tmp_path / (version + ".exe")
        subprocess.run([str(CSC), "/nologo", "/out:" + str(setup), str(source)], capture_output=True, check=True)
        latest = release(version, setup.read_bytes())
        app = latest["asset"]
        spec = {**app, "urls": [app["url"]]}
        target = cached(cache, spec)
        target.parent.mkdir(parents=True)
        target.write_bytes(setup.read_bytes())
        if root.exists():
            (root / "保留作品.txt").write_text("原作品", encoding="utf-8")
        with server(json.dumps(latest).encode()) as (url, _):
            manifest = {"version": "0.4.200", "updateChannel": url + "/latest.json", "application": asset("https://modelscope.cn/old.exe"), "runtime": [], "models": []}
            invoke(engine, "maintain", root, cache, write(tmp_path / "launcher.json", manifest))
        assert (root / "app/server.py").read_text() == version
        assert json.loads((root / "outputs/launcher/state.json").read_text())["version"] == version
    with server(b"no update request expected") as (url, calls):
        manifest["updateChannel"] = url + "/offline.json"
        invoke(engine, "maintain-launch", root, cache, write(tmp_path / "launcher.json", manifest))
        assert calls == [], "安装后的日常启动不应依赖更新通道联网"
    assert (root / "保留作品.txt").read_text(encoding="utf-8") == "原作品"


def test_installed_catalog_replaces_old_bootstrap_models(engine, tmp_path):
    scripts = tmp_path / "customer/scripts"
    scripts.mkdir(parents=True)
    model = asset("https://modelscope.cn/new-model")
    write(scripts / "h3-models.json", {"models": {"diffusion_models/new-ref2va.safetensors": model}})
    manifest = {"updateChannel": "https://modelscope.cn/latest.json", "models": [{"feature": "h3", "path": "vendor/ComfyUI/models/old.bin"}]}
    result = invoke(engine, "catalog", scripts.parent, write(tmp_path / "launcher.json", manifest))
    selected = json.loads(result.stdout)
    assert [item["path"] for item in selected["models"]] == ["vendor/ComfyUI/models/diffusion_models/new-ref2va.safetensors"]
    assert selected["models"][0]["feature"] == "reference"


def test_current_standard_publication_proof_is_checked(tmp_path):
    from scripts.installer.build_lightweight_launcher import verify_publication
    latest = release("0.4.200")
    app = latest["asset"]
    proof = {**latest, "verified": True, "anonymous_full_download": True, "public_payload_backend_verified": True, "payload_files": 702, "web_hashes": 293}
    path = write(tmp_path / "final-public-verification.json", proof)
    manifest = {"version": latest["version"], "application": {**app, "urls": [app["url"]]}}
    verify_publication(tmp_path, manifest)
    proof["asset"]["sha256"] = "0" * 64
    write(path, proof)
    with pytest.raises(ValueError, match="凭据不匹配"):
        verify_publication(tmp_path, manifest)
