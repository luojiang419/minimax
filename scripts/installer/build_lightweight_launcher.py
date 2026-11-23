"""构建只包含维护引擎及固定清单的 Windows 原生启动器；不上传任何资源。"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).parent / "launcher"
BASE = "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_remote(url):
    with urllib.request.urlopen(url, timeout=40) as response:
        return json.load(response)


def asset(name, spec, urls=None):
    return {"name": name, "size": spec["size"], "sha256": spec["sha256"], "urls": urls or spec["urls"]}


def public_probe(spec):
    """匿名单字节验证地址、大小及 Range；大包不重复完整回下载。"""
    errors = []
    for url in spec["urls"]:
        try:
            request = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": "MiniMax-H3-Launcher-build"})
            with urllib.request.urlopen(request, timeout=40) as response:
                if response.status == 200 and spec['size'] <= 2 * 1024**2:
                    # 魔塔小文本 CDN 有时返回 HTTP 200 + 单字节 Content-Range；重新完整读取再核验。
                    if response.headers.get('Content-Range'):
                        with urllib.request.urlopen(url, timeout=40) as full:
                            data = full.read(spec['size'] + 1)
                    else:
                        data = response.read(spec['size'] + 1)
                    if len(data) != spec['size'] or hashlib.sha256(data).hexdigest() != spec['sha256']:
                        raise ValueError('公开小文件大小或哈希不匹配')
                    return {'url': url, 'size': spec['size'], 'rangeVerified': False, 'fullVerified': True}
                if response.status != 206 or response.headers.get("Content-Range") != f"bytes 0-0/{spec['size']}":
                    raise ValueError("公开 Range 或大小不匹配")
                if len(response.read(2)) != 1:
                    raise ValueError("单字节响应不匹配")
            return {"url": url, "size": spec["size"], "rangeVerified": True, "fullReadback": False}
        except (OSError, ValueError) as error:
            errors.append(f"{url}: {error}")
    raise ValueError("下载源不可公开访问：" + "; ".join(errors))


def create_lock(release: Path, source: Path):
    # 使用已通过标准构建／发布校验的隔离源码，不将当前工作区的用户改动混入旧发行包。
    if not source.is_dir():
        raise ValueError("需要包含 source/ 的标准工作台构建目录")
    sys.path.insert(0, str(Path(__file__).parent))
    from check_h3_release import check_receipt
    latest = json.loads((release / "latest.json").read_text(encoding="utf-8-sig"))
    application = latest["asset"]
    built = check_receipt(source, release / "h3-build-receipt.json", release / application["name"])
    if built["app_version"] != latest["version"]:
        raise ValueError("应用版本与构建凭据不一致")
    remote = read_remote(application["url"].rsplit("/", 3)[0] + "/latest.json")
    if remote["version"] != latest["version"] or remote["asset"] != application:
        raise ValueError("所选构建不是公开最新版本，请先使用标准发布流程发布工作台")
    runtime_version = "0.4.66"
    runtime_url = BASE + f"/aux-runtime/{runtime_version}"
    runtime = read_remote(runtime_url + "/manifest.json")
    if runtime["version"] != runtime_version:
        raise ValueError("基础运行时版本不一致")
    manifest = {
        "schema": 1, "version": latest["version"], "runtimeVersion": runtime_version,
        "application": asset(application["name"], application, [application["url"]]),
        "runtime": [asset(item["name"], item, [runtime_url + "/" + item["name"]]) for item in runtime["files"]],
        "models": [],
        "prerequisites": [],
    }
    for name, url in (
        ("VC_redist.x64.exe", "https://aka.ms/vc14/vc_redist.x64.exe"),
        ("MicrosoftEdgeWebview2Setup.exe", "https://go.microsoft.com/fwlink/p/?LinkId=2124703"),
    ):
        # 固定 Microsoft 重定向后的不可变 CDN 地址，避免 fwlink 升级导致旧哈希失效。
        with urllib.request.urlopen(url, timeout=40) as response:
            data = response.read()
            final_url = response.url
        if not urllib.parse.urlsplit(final_url).hostname.endswith(".microsoft.com") or not data.startswith(b"MZ"):
            raise ValueError("Microsoft 系统运行库地址或格式无效")
        manifest["prerequisites"].append(asset(name, {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}, [final_url]))
    metadata = read_remote("https://modelscope.cn/api/v1/models/Comfy-Org/MiniMax-H3/repo/files?Revision=master&Recursive=true")
    files = {item["Path"]: item for item in metadata["Data"]["Files"]}
    h3_files = [
        "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "vae/minimax_h3_video_vae_fp16.safetensors", "vae/minimax_h3_audio_vae_fp32.safetensors",
        "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors",
    ]
    for path in h3_files:
        spec = {"size": files[path]["Size"], "sha256": files[path]["Sha256"]}
        urls = [f"https://modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/master/{path}",
                f"https://hf-mirror.com/Comfy-Org/MiniMax-H3/resolve/main/{path}"]
        manifest["models"].append({"path": "vendor/ComfyUI/models/" + path, **spec,
                                   "feature": "reference" if "ref2va" in path else "h3",
                                   "parts": [asset(Path(path).name, spec, urls)]})
    qwen = json.loads((source / "scripts/qwen21-models.json").read_text(encoding="utf-8"))
    for path, spec in qwen["models"].items():
        manifest["models"].append({"path": "vendor/ComfyUI/models/" + path,
                                   "feature": "image", "size": spec["size"], "sha256": spec["sha256"],
                                   "parts": [asset(part.get("name", Path(path).name), part) for part in spec.get("parts", [spec])]})
    return manifest, built


def full_catalog(manifest: dict, source: Path):
    """完整本地配置；从已发布源码读取全部资源，避免把开发区未发布改动带入客户机。"""
    def read(name):
        return json.loads((source / name).read_text(encoding="utf-8"))

    def constants(name):
        result = {}
        for node in ast.parse((source / name).read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                try:
                    result[node.targets[0].id] = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    pass
        return result

    def add(path, feature, spec, urls=None):
        urls = [url for url in (urls or spec['urls'])
                if urllib.parse.urlsplit(url).hostname in {'modelscope.cn', 'hf-mirror.com'}]
        if not urls:
            raise ValueError('缺少启动器支持的国内模型源：' + path)
        model = {"path": path, "feature": feature, "size": spec["size"], "sha256": spec["sha256"],
                 "parts": [asset(Path(path).name, spec, urls)]}
        previous = next((m for m in manifest["models"] if m["path"] == path), None)
        if previous:
            if previous != model:
                raise ValueError("完整资源与原快照不一致：" + path)
        else:
            manifest["models"].append(model)

    manifest.update(schema=2, profile="complete-local-v1", defaultFeatures=["h3", "reference", "image", "clone", "background"])
    extra = constants("scripts/download_h3_models.py")
    for prefix, folder, repo in (
        ("NSFW", "loras", "SexGod1979/AfterMidnight-MiniMax-H3-NSFW"),
        ("NAUGHTYTIMES", "loras", "SexGod1979/NaughtyTimes-MiniMax-H3"),
        ("HERETIC", "text_encoders", "sakamakismile/Qwen3-VL-32B-Heretic-MiniMax-H3-NVFP4"),
    ):
        name = extra[prefix + "_FILENAME"]
        spec = {"size": extra[prefix + "_SIZE"], "sha256": extra[prefix + "_SHA256"]}
        add(f"vendor/ComfyUI/models/{folder}/{name}", "h3", spec,
            [f"https://hf-mirror.com/{repo}/resolve/{extra[prefix + '_REVISION']}/{name}"])
    if (source / 'scripts/h3-vsa-models.json').is_file():
        vsa = read('scripts/h3-vsa-models.json')
        add('vendor/ComfyUI/models/diffusion_models/' + vsa['filename'], 'h3', vsa)
    control = constants("app/clone_control_runtime.py")
    add("vendor/ComfyUI/models/controlnet/" + control["MODEL_NAME"], "clone",
        {"size": control["MODEL_SIZE"], "sha256": control["MODEL_SHA256"]},
        ["https://modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/master/model_patches/" + control["MODEL_NAME"]])
    clone = read("scripts/clone-models.json")
    clone["tracking_python_source"]["urls"] = [
        "https://gh-proxy.com/https://github.com/facebookresearch/sam2/archive/2b90b9f5ceec907a1c18123530e92e794ad901a4.zip",
        "https://ghfast.top/https://github.com/facebookresearch/sam2/archive/2b90b9f5ceec907a1c18123530e92e794ad901a4.zip",
    ]
    clone["models"]["tracking/sam2.1_hiera_tiny.pt"]["urls"] = [
        "https://hf-mirror.com/facebook/sam2.1-hiera-tiny/resolve/main/sam2.1_hiera_tiny.pt"]
    for path, spec in clone["models"].items():
        urls = [url for url in spec["urls"] if urllib.parse.urlsplit(url).hostname in {"modelscope.cn", "hf-mirror.com"}]
        if not urls:
            raise ValueError("缺少国内模型下载源：" + path)
        add("models/clone/" + path, "clone", spec, urls)
    qwen = read("scripts/qwen21-dependencies.json")
    background = read("scripts/qwen21-background-dependencies.json")
    launcher = json.loads((ROOT / 'scripts/launcher-dependencies.json').read_text(encoding='utf-8'))
    from check_h3_release import validate_launcher_manifest
    validate_launcher_manifest(launcher)
    support = [qwen["nodes"], qwen["backend"], background["archive"], clone["quality_python_dependencies"],
               launcher['archive'], *clone["llama_archives"].values()]
    support += list(read("scripts/qwen21-background-model.json")["files"].values())
    manifest["support"] = {"clone": clone, "launcher": launcher, "assets": support}
    manifest["supplementalBytes"] = sum(spec["size"] for spec in support) + 2 * 1024**3
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--application-release", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, help="与 h3-build-receipt.json 完全匹配的源码；默认 source/")
    parser.add_argument("--asset-snapshot", type=Path, help="仅重做界面时，复用已验证快照内的固定资源与公开验证凭据")
    parser.add_argument('--bundle-application', action='store_true', help='内嵌本次标准构建应用包；无需先公开发布应用，远程依赖仍需公开核验')
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise ValueError("请使用新的输出目录，禁止覆盖已生成的启动器快照")
    source = (args.source_root or args.application_release / "source").resolve()
    checks = None
    if args.asset_snapshot:
        previous = args.asset_snapshot.resolve()
        receipt = json.loads((previous / "launcher-build-receipt.json").read_text(encoding="utf-8"))
        if receipt["manifest_sha256"] != digest(previous / "launcher.json") or receipt["launcher_sha256"] != digest(previous / "MiniMax-H3-Launcher.exe"):
            raise ValueError("复用快照的启动器或资源清单与凭据不一致")
        if not args.bundle_application and receipt["application_receipt_sha256"] != digest(args.application_release / "h3-build-receipt.json"):
            raise ValueError("复用资源快照与应用构建凭据不一致")
        manifest = json.loads((previous / "launcher.json").read_text(encoding="utf-8"))
        if args.bundle_application:
            latest = json.loads((args.application_release / 'latest.json').read_text(encoding='utf-8-sig'))
            app = latest['asset']
            manifest.update(version=latest['version'], application=asset(app['name'], app, [app['url']]), applicationEmbedded=True)
            # 从当前完整清单重建基础模型，避免旧启动器快照阻止固定 revision 更新。
            manifest['models'] = []
            for filename, feature in [('h3-models.json', 'h3'), ('qwen21-models.json', 'image')]:
                for path, spec in json.loads((source / 'scripts' / filename).read_text(encoding='utf-8'))['models'].items():
                    manifest['models'].append({'path': 'vendor/ComfyUI/models/' + path, 'feature': 'reference' if 'ref2va' in path else feature,
                        'size': spec['size'], 'sha256': spec['sha256'],
                        'parts': [asset(p.get('name', Path(path).name), p) for p in spec.get('parts', [spec])]})
        sys.path.insert(0, str(Path(__file__).parent))
        from check_h3_release import check_receipt
        built = check_receipt(source, args.application_release / "h3-build-receipt.json", args.application_release / manifest["application"]["name"])
        checks = receipt["anonymous_download_checks"]
        if not checks or not all(item.get("rangeVerified") or item.get('fullVerified') for item in checks):
            raise ValueError("复用资源缺少公开下载验证")
        if manifest["version"] != built["app_version"]:
            raise ValueError("复用资源的应用版本不一致")
    else:
        if args.bundle_application:
            raise ValueError('内嵌应用构建必须提供已验证 --asset-snapshot，以复用固定基础运行时')
        manifest, built = create_lock(args.application_release.resolve(), source)
    old_checks = checks or []
    old_assets = [manifest["application"], *manifest["runtime"], *(p for m in manifest["models"] for p in m["parts"])]
    old_assets += manifest.get('support', {}).get('assets', [])
    old_verified = {(a["urls"][0], a["size"], a["sha256"]) for a in old_assets
                    if any(c["url"] in a["urls"] and c["size"] == a["size"] for c in old_checks)}
    manifest = full_catalog(manifest, source)
    if args.bundle_application:
        # 应用可以本地内嵌；依赖仍必须是已公开的完整快照，禁止绕过发布约束。
        from check_h3_release import public_manifest_url
        for name in ('h3-dependencies.json', 'qwen21-dependencies.json', 'qwen21-background-dependencies.json', 'launcher-dependencies.json'):
            expected = json.loads((source / 'scripts' / name).read_text(encoding='utf-8'))
            if read_remote(public_manifest_url(expected)) != expected:
                raise ValueError('公开依赖清单与本次构建不一致：' + name)
    # 依赖公开验证证明必须来自同一标准发行目录，完整快照由标准发布器维护。
    proofs = ["h3-dependencies-verification.json", "qwen-dependencies-verification.json",
              "background-dependencies-verification.json", "qwen-models-verification.json", "publication-verification.json"]
    for name in proofs:
        if not args.bundle_application and not (args.application_release / name).is_file():
            raise ValueError(f"缺少标准发布验证凭据：{name}")
    checks = list(old_checks)
    for spec in [manifest["application"], *manifest["runtime"],
                 *(part for model in manifest["models"] for part in model["parts"]), *manifest["support"]["assets"]]:
        if args.bundle_application and spec is manifest['application']:
            continue
        if (spec["urls"][0], spec["size"], spec["sha256"]) in old_verified:
            continue
        checks.append(public_probe(spec))
        print("公开下载检查通过：" + spec.get("name", spec["urls"][0].rsplit("/", 1)[-1]), flush=True)
    output.mkdir(parents=True)
    lock = output / "launcher.json"
    lock.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    csc = Path("C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe")
    # 与用户运行相同的原生清单门禁，构建阶段发现不支持的备用下载域名等问题。
    with tempfile.TemporaryDirectory(prefix='minimax-launcher-check-') as temporary:
        validator = Path(temporary) / 'ValidateManifest.exe'
        subprocess.run([str(csc), '/nologo', '/platform:x64', '/main:MiniMaxBootstrap.TestHarness',
                        '/out:' + str(validator), '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
                        '/reference:System.Management.dll', '/reference:System.Web.Extensions.dll',
                        str(SOURCE / 'Engine.cs'), str(SOURCE / 'TestHarness.cs')], check=True)
        subprocess.run([str(validator), 'validate', str(lock)], check=True)
    exe = output / "MiniMax-H3-Launcher.exe"
    command = [str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/utf8output",
               "/out:" + str(exe), "/win32manifest:" + str(SOURCE / "app.manifest"),
               "/win32icon:" + str(ROOT / "desktop-workbench/src-tauri/icons/icon.ico"),
               "/resource:" + str(lock) + ",launcher.json",
               "/resource:" + str(SOURCE / "repair_environment.py") + ",repair_environment.py",
               "/resource:" + str(SOURCE / "assets/creation-flow.svg") + ",creation-flow.svg",
               "/resource:" + str(SOURCE / "assets/celebration.svg") + ",celebration.svg",
               "/resource:" + str(SOURCE / "assets/disk-local.png") + ",disk-local.png",
               "/resource:" + str(ROOT / "desktop-workbench/src-tauri/icons/128x128.png") + ",brand.png"]
    command += ["/reference:" + name + ".dll" for name in (
        "System.Windows.Forms", "System.Drawing", "System.Web.Extensions", "System.Management", "Microsoft.CSharp", "System.Xml.Linq", "Accessibility")]
    if args.bundle_application:
        command.append('/resource:' + str(args.application_release / manifest['application']['name']) + ',application.exe')
    sources = ("Engine.cs", "Program.cs", "LauncherForm.cs", "FeatureDialog.cs", "StudioControls.cs", "SvgMotion.cs", "repair_environment.py", "app.manifest", "assets/creation-flow.svg", "assets/celebration.svg", "assets/disk-local.png")
    command += [str(SOURCE / name) for name in sources if name.endswith(".cs")]
    subprocess.run(command, check=True)
    receipt = {"schema": 1, "version": manifest["version"], "launcher_sha256": digest(exe),
               "launcher_size": exe.stat().st_size, "manifest_sha256": digest(lock),
               "sources": {name: digest(SOURCE / name) for name in sources},
               "application_receipt_sha256": digest(args.application_release / "h3-build-receipt.json"),
               "dependency_version": built["dependency_version"], "anonymous_download_checks": checks,
               "asset_verification_reused_from": str(args.asset_snapshot.resolve()) if args.asset_snapshot else None,
               "application_embedded": args.bundle_application, "published": False}
    (output / "launcher-build-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(f"轻量启动器已构建（未发布）：{exe}，{exe.stat().st_size:,} 字节", flush=True)


if __name__ == "__main__":
    main()
