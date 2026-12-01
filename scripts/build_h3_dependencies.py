"""从本机已验证环境制作版本化 H3 节点与后端兼容包，不包含模型及用户数据。"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.apply_h3_turing_compat import validate_compat_source
VERSION = "20261025-turing-1"
BACKGROUND_VERSION = '20261017-background-2'
COMFY_VERSION = "0.33.4"
H3_COMMIT = "2c5b1a1176d9ad0e39f5112b7246b7c5ba2254b0"
PACKAGES = {"comfy-kitchen": "0.2.39", "comfy-aimdo": "0.4.13", "blake3": "1.0.9",
            "simpleeval": "1.0.7", "gguf": "0.19.0"}
EXCLUDED = {".git", ".github", "__pycache__", ".pytest_cache", "tests", "tests-unit", "benchmarks"}
CORE_DIRS = {"comfy", "comfy_api", "comfy_api_nodes", "comfy_execution", "comfy_extras", "comfy_config",
             "app", "api_server", "alembic_db", "blueprints", "middleware", "utils"}


def build_background(output: Path, manifest: Path, version: str, repo: str) -> None:
    """完整解析非 extra 依赖闭包，保留许可；只复用运行时配套的 torch/torchvision。"""
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    if sys.platform != 'win32' or sys.version_info[:2] != (3, 12) or platform.machine().lower() not in {'amd64', 'x86_64'}:
        raise RuntimeError('透明背景依赖只能从 Windows x64 Python 3.12 构建')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', version) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ValueError('依赖版本或魔塔仓库名称非法')
    site = (ROOT / '.venv/Lib/site-packages').resolve()
    distributions = {canonicalize_name(d.metadata['Name']): d for d in metadata.distributions(path=[str(site)])}
    packages, files = {}, {}
    pending = [Requirement(name) for name in ('timm==1.0.27', 'transformers==5.14.1', 'einops==0.8.2', 'kornia==0.8.3', 'numpy', 'pillow')]
    while pending:
        requirement = pending.pop()
        if requirement.marker and not requirement.marker.evaluate({'extra': ''}):
            continue
        name = canonicalize_name(requirement.name)
        if name in {'torch', 'torchvision'}:
            continue
        dist = distributions.get(name)
        if dist is None or dist.version not in requirement.specifier:
            raise RuntimeError(f'透明背景缺少满足要求的依赖：{requirement}')
        if name in packages:
            continue
        packages[name] = dist.version
        pending.extend(Requirement(item) for item in dist.requires or [])
        for item in dist.files or ():
            source = Path(dist.locate_file(item)).resolve()
            if (source.is_file() and source.is_relative_to(site) and '__pycache__' not in source.parts
                    and source.suffix not in {'.pyc', '.pyo'}):
                files['python/' + source.relative_to(site).as_posix()] = source
    output.mkdir(parents=True, exist_ok=True)
    spec = {'schema': 1, 'feature': 'qwen-background', 'version': version,
            'python': '3.12', 'platform': 'win_amd64', 'base_packages': ['torch', 'torchvision'],
            'packages': dict(sorted(packages.items())),
            'archive': make_archive(output, 'qwen-background-win-py312.zip', files, version, repo)}
    manifest.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'透明背景完整依赖快照：{len(packages)} packages', flush=True)


def build_launcher(output: Path, manifest: Path, version: str, repo: str, sam_archive: Path) -> None:
    """补齐克隆／跟踪／超分的完整非 PyTorch 依赖闭包，固定官方 SAM2 源码。"""
    import tempfile
    from zipfile import ZipFile

    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    if sys.platform != 'win32' or sys.version_info[:2] != (3, 12):
        raise RuntimeError('完整安装依赖需要 Windows Python 3.12 构建')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', version):
        raise ValueError('依赖版本非法')
    if hashlib.sha256(sam_archive.read_bytes()).hexdigest() != 'fe93082a71a885a427894b1eab76341768781b6b58a298a0717e03862097d137':
        raise ValueError('SAM2 官方源码快照校验不符')
    site = ROOT / '.venv/Lib/site-packages'
    distributions = {canonicalize_name(d.metadata['Name']): d for d in metadata.distributions(path=[str(site)])}
    pending = [Requirement(name) for name in ('hydra-core==1.3.2', 'iopath==0.1.10', 'spandrel==0.4.2', 'easydict==1.13', 'numpy', 'pillow', 'tqdm')]
    files, packages = {}, {}
    while pending:
        requirement = pending.pop()
        if requirement.marker and not requirement.marker.evaluate({'extra': ''}):
            continue
        name = canonicalize_name(requirement.name)
        if name in {'torch', 'torchvision'}:
            continue
        dist = distributions.get(name)
        if dist is None or dist.version not in requirement.specifier:
            raise RuntimeError(f'完整安装缺少依赖：{requirement}')
        if name in packages:
            continue
        packages[name] = dist.version
        pending.extend(Requirement(item) for item in dist.requires or [])
        for item in dist.files or ():
            source = Path(dist.locate_file(item)).resolve()
            if source.is_file() and source.is_relative_to(site.resolve()) and '__pycache__' not in source.parts and source.suffix not in {'.pyc', '.pyo'}:
                files['python/' + source.relative_to(site.resolve()).as_posix()] = source
    output.mkdir(parents=True, exist_ok=True)
    commit = '2b90b9f5ceec907a1c18123530e92e794ad901a4'
    with tempfile.TemporaryDirectory(prefix='launcher-source-', dir=output) as temporary:
        staging = Path(temporary)
        with ZipFile(sam_archive) as archive:
            prefix = f'sam2-{commit}/sam2/'
            for info in archive.infolist():
                if info.is_dir() or not info.filename.startswith(prefix) or ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    continue
                relative = info.filename[len(prefix):]
                if '..' in relative.split('/') or ':' in relative or '\\' in relative:
                    raise ValueError('SAM2 源码路径非法')
                destination = staging / 'sam2' / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(archive.read(info))
                files['python/sam2/' + relative] = destination
            license_file = staging / 'SAM2-LICENSE'
            license_file.write_bytes(archive.read(f'sam2-{commit}/LICENSE'))
            files['python/sam2/LICENSE'] = license_file
        spec = {'schema': 1, 'feature': 'launcher', 'version': version, 'python': '3.12', 'platform': 'win_amd64',
                'base_packages': ['torch', 'torchvision'], 'packages': dict(sorted(packages.items())), 'sam2_commit': commit,
                'archive': make_archive(output, 'launcher-python-win-py312.zip', files, version, repo)}
        manifest.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'完整安装依赖：{len(packages)} 个包，{len(files)} 个文件', flush=True)


def tree(source: Path, prefix: str) -> dict[str, Path]:
    return {f"{prefix}/{p.relative_to(source).as_posix()}": p for p in source.rglob("*")
            if p.is_file() and not EXCLUDED.intersection(p.relative_to(source).parts)
            and p.suffix not in {".pyc", ".pyo", ".log"}}


def build_workflow(output: Path, manifest: Path, version: str, repo: str, source: Path, base_version: str = VERSION) -> None:
    """封装已实测扩展环境的完整快照，不携带模型、基础 Python 或 PyTorch。"""
    import tempfile
    from app.workflow_dependencies import validate_manifest
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', version):
        raise ValueError('扩展依赖版本无效')
    files = {}
    code = (source / 'python_packages/diffusers/__init__.py').read_text(encoding='utf-8')
    diffusers_version = re.search(r'__version__\s*=\s*[\'"]([^\'"]+)', code).group(1)
    for folder in ('custom_nodes', 'python_packages'):
        for name, path in tree(source / folder, folder).items():
            parts = Path(name).parts
            if (any(p in {'node_modules', 'torch', 'torchvision', 'torchaudio', 'bin', 'Scripts', 'include'} for p in parts)
                    or path.name == 'direct_url.json' or path.suffix.lower() in {'.safetensors', '.gguf', '.pth', '.onnx'}):
                continue
            if any(p.startswith('diffusers-') and p.endswith('.dist-info') and p != f'diffusers-{diffusers_version}.dist-info' for p in parts):
                continue
            files[name] = path
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='workflow-package-') as temporary:
        portable = Path(temporary) / 'config.yaml'
        import yaml
        config = yaml.safe_load((source / 'custom_nodes/ComfyUI-Frame-Interpolation/config.yaml').read_text(encoding='utf-8'))
        config['ckpts_path'] = './ckpts'
        portable.write_text(yaml.safe_dump(config), encoding='utf-8')
        files['custom_nodes/ComfyUI-Frame-Interpolation/config.yaml'] = portable
        impact = Path(temporary) / 'impact-pack.ini'
        impact.write_text('[default]\nsam_editor_cpu = False\nsam_editor_model = sam_vit_b_01ec64.pth\n'
                          'custom_wildcards =\ndisable_gpu_opencv = True\nwildcard_cache_limit_mb = 50\n', encoding='utf-8')
        files['custom_nodes/ComfyUI-Impact-Pack/impact-pack.ini'] = impact
        spec = {'schema': 1, 'feature': 'workflow', 'version': version, 'python': '3.12', 'platform': 'win_amd64',
                'base_dependency_version': base_version, 'base_packages': ['torch', 'torchvision'],
                'archive': make_archive(output, 'workflow-extensions-win-py312.zip', files, version, repo)}
    validate_manifest(spec)
    manifest.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def make_archive(output: Path, name: str, files: dict[str, Path], version: str = VERSION, repo: str = "jiangjiang419/minimaxh3") -> dict:
    target = output / name
    if target.exists():
        raise FileExistsError(target)
    hashes = {}
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for relative, path in sorted(files.items()):
            data = path.read_bytes()
            hashes[relative] = hashlib.sha256(data).hexdigest()
            archive.writestr(relative, data)
    result = {"urls": [f"https://modelscope.cn/models/{repo}/resolve/master/h3-deps/{version}/{name}"],
              "size": target.stat().st_size, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "files": hashes}
    print(f"{name}: {len(files)} files, {result['size']} bytes, {result['sha256']}", flush=True)
    return result


def build_minimax_image(output, manifest, version, repo):
    import zipfile
    output.mkdir(parents=True,exist_ok=True)
    payload=ROOT/'comfy_extensions/minimax_image_compat'
    source=json.loads((payload/'manifest.json').read_text(encoding='utf-8'))
    files={item['path']:item['sha256'] for item in source['files']}
    files['LICENSE']=hashlib.sha256((payload/'LICENSE').read_bytes()).hexdigest()
    target=output/'image-core.zip'
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        for name,sha in files.items():
            raw=(payload/name).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('图片依赖源校验失败')
            z.writestr(name,raw)
    base_path=ROOT/'scripts/h3-dependencies.json';base=json.loads(base_path.read_text(encoding='utf-8'))
    complete=dict(base['backend']['files']);complete.update({'comfy/'+k:v for k,v in files.items() if k.endswith('.py')})
    data={'schema':1,'feature':'minimax-image','version':version,'base_dependency_version':base['version'],
          'base_manifest_sha256':hashlib.sha256(base_path.read_bytes()).hexdigest(),'python':'3.12','platform':'win_amd64',
          'complete_backend_files':complete,'complete_node_files':base['nodes']['files'],
          'archive':{'size':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'files':files,
                     'urls':[f'https://modelscope.cn/models/{repo}/resolve/master/h3-deps/{version}/image-core.zip']}}
    manifest.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def main(output: Path, manifest: Path, version: str = VERSION, repo: str = "jiangjiang419/minimaxh3",
         comfy: Path | None = None, package_site: Path | None = None,
         additional_sites: list[Path] | None = None, vsa: bool = True, profile: Path | None = None) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", version) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("依赖版本或魔塔仓库名称非法")
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("必须使用已验证的 Windows x64 Python 3.12 环境")
    comfy = comfy or ROOT / "vendor/ComfyUI"
    plugin = comfy / "custom_nodes/H3-Optimizations"
    if (plugin / ".minimax-commit").read_text(encoding="utf-8-sig").strip() != H3_COMMIT:
        raise RuntimeError("H3 插件版本与固定提交不一致")
    settings = json.loads(profile.read_text(encoding='utf-8')) if profile else {}
    comfy_version = settings.get('comfy_version', COMFY_VERSION)
    if f'"{comfy_version}"' not in (comfy / "comfyui_version.py").read_text(encoding="utf-8"):
        raise RuntimeError("ComfyUI 版本与已验证版本不一致")
    validate_compat_source(comfy)
    if comfy_version == '0.43.0':
        from scripts.installer.check_h3_release import CORE_043_REQUIRED
        missing = [name for name in CORE_043_REQUIRED if not (comfy / name.removeprefix('comfy/')).is_file()]
        if missing:
            raise RuntimeError('完整核心源码缺少：' + ', '.join(sorted(missing)))
    nodes = tree(plugin, "custom_nodes/H3-Optimizations")
    gguf = comfy / "custom_nodes/ComfyUI-GGUF"
    if not (gguf / "__init__.py").is_file():
        raise RuntimeError("完整快照缺少 ComfyUI-GGUF")
    nodes.update(tree(gguf, "custom_nodes/ComfyUI-GGUF"))
    kj = comfy / 'custom_nodes/ComfyUI-KJNodes'
    if not (kj / '__init__.py').is_file():
        raise RuntimeError('完整快照缺少 SageAttention 注册节点 ComfyUI-KJNodes')
    nodes.update(tree(kj, 'custom_nodes/ComfyUI-KJNodes'))
    nodes.update(tree(ROOT / "third_party/h3-fun-control", "custom_nodes/minimax_clone_depth_control"))
    for name in ("minimax_unbounded_scheduler", "minimax_canvas_loader", "h3_generation_diagnostics"):
        nodes.update(tree(ROOT / "comfy_extensions" / name, f"custom_nodes/{name}"))
    packages = dict(PACKAGES)
    packages.update(settings.get('packages', {}))
    for name in settings.get('nodes', []):
        source = comfy / 'custom_nodes' / name
        if not (source / '__init__.py').is_file():
            raise RuntimeError(f'完整快照缺少节点：{name}')
        nodes.update(tree(source, f'custom_nodes/{name}'))
    if vsa:
        packages.setdefault("comfy-kitchen", "0.2.39")
        for name in ("comfy/ldm/minimax/model.py", "comfy/model_detection.py"):
            if "gate_compress" not in (comfy / name).read_text(encoding="utf-8"):
                raise RuntimeError("VSA 核心缺少完整 gate 加载支持")
        nodes.update(tree(ROOT / "third_party/fasth3-vsa", "custom_nodes/minimax_fasth3_vsa"))
    backend = {}
    for directory in CORE_DIRS:
        backend.update(tree(comfy / directory, f"comfy/{directory}"))
    for p in comfy.iterdir():
        if p.is_file() and (p.suffix in {".py", ".toml", ".ini"} or p.name in {"LICENSE", "README.md", "requirements.txt"}):
            backend[f"comfy/{p.name}"] = p
    site = (package_site or ROOT / ".venv/Lib/site-packages").resolve()
    sites = [site, *(p.resolve() for p in additional_sites or [])]
    for name, package_version in packages.items():
        candidates = [(d, s) for s in sites for d in metadata.distributions(path=[str(s)])
                      if d.metadata["Name"].lower().replace("_", "-") == name and d.version == package_version]
        if not candidates:
            raise RuntimeError(f"缺少已验证依赖：{name}=={package_version}")
        dist, selected_site = candidates[0]
        for item in dist.files or ():
            source = Path(dist.locate_file(item)).resolve()
            if source.is_file() and source.is_relative_to(selected_site) and "__pycache__" not in source.parts and source.suffix not in {".pyc", ".pyo"}:
                backend[f"python/{source.relative_to(selected_site).as_posix()}"] = source
    for relative, digest in settings.get('compat_files', {}).items():
        if Path(relative).is_absolute() or ':' in relative or '..' in relative.replace('\\', '/').split('/'):
            raise ValueError('兼容库路径非法')
        candidates = [s / relative for s in sites if (s / relative).is_file()]
        selected = next((p for p in candidates if hashlib.sha256(p.read_bytes()).hexdigest() == digest), None)
        if selected is None:
            raise RuntimeError('缺少已验证的兼容库：' + relative)
        backend['python/' + relative] = selected
    output.mkdir(parents=True, exist_ok=True)
    spec = {"schema": 1, "version": version, "comfy_version": comfy_version,
            "backend_revision": settings.get('backend_revision') or ("h3-0.33.4-qwen21-vsa-turing.1" if vsa else "h3-0.33.4-qwen21-turing.1"),
            "features": ["h3", "qwen-image-2.1", "h3-turing-fp32-fallback"] + (["fasth3-vsa"] if vsa else []) + settings.get('features', []),
            "h3_commit": H3_COMMIT, "python": "3.12", "platform": "win_amd64", "packages": packages,
            "nodes": make_archive(output, "h3-nodes.zip", nodes, version, repo),
            "backend": make_archive(output, "h3-backend-win-py312.zip", backend, version, repo)}
    if settings.get('comfy_commit'):
        spec['comfy_commit'] = settings['comfy_commit']
    if settings.get('launch_args'):
        spec['launch_args'] = settings['launch_args']
    if settings.get('compat_files'):
        spec['compat_files'] = settings['compat_files']
    manifest.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument('--arm64', action='store_true', help='准备 Windows ARM64 NVIDIA 原生完整依赖快照')
    parser.add_argument('--arm64-source-bundle', type=Path)
    parser.add_argument('--media-root', type=Path)
    parser.add_argument('--service-python-stage',type=Path,help='已实测的独立服务Python目录')
    parser.add_argument("--manifest", type=Path, help='默认按所选功能写入对应清单')
    parser.add_argument("--version", help="依赖内容变化时必须使用新的不可覆盖版本")
    parser.add_argument("--repo", default="jiangjiang419/minimaxh3")
    parser.add_argument("--comfy-dir", type=Path, help="已验证的完整公共后端源码目录")
    parser.add_argument("--package-site", type=Path, help="用于兼容覆盖包的已验证 site-packages")
    parser.add_argument("--additional-package-site", type=Path, action="append", help="补充依赖来源，按固定版本选择")
    parser.add_argument('--profile', type=Path, help='已验证的新核心完整节点和Python版本配置')
    parser.add_argument('--background-only', action='store_true', help='构建透明背景独立 Python 完整依赖，不替换 PyTorch')
    parser.add_argument('--vsa', action='store_true', default=True, help='完整 Windows 快照持续包含 FastH3 VSA')
    parser.add_argument('--launcher-only', action='store_true')
    parser.add_argument('--sam-archive', type=Path)
    parser.add_argument('--linux', action='store_true', help='从已验证Linux节点构建独立完整兼容快照')
    parser.add_argument('--workflow-source', type=Path, help='构建已验证扩展目录中的完整节点与 Python 补充依赖')
    parser.add_argument('--moss', action='store_true', help='构建 MOSS 独立后端完整快照，不替换 H3 或 PyTorch')
    parser.add_argument('--node-source', type=Path, action='append', help='已验证的完整第三方节点目录')
    parser.add_argument('--base-dependency-version', help='扩展包绑定的完整核心版本，默认读取当前H3清单')
    parser.add_argument('--minimax-image', action='store_true', help='MiniMax图片完整累计兼容快照，复用基础Python依赖')
    args = parser.parse_args()
    base_version = args.base_dependency_version
    if args.workflow_source or args.moss:
        base_version = base_version or json.loads((ROOT/'scripts/h3-dependencies.json').read_text(encoding='utf-8'))['version']
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', base_version):
            parser.error('核心依赖版本无效')
    if args.service_python_stage:
        from scripts.build_service_python import build
        build(args.service_python_stage.resolve(),args.output.resolve(),args.manifest or ROOT/'scripts/service-python.json')
    elif args.arm64:
        if not args.arm64_source_bundle or not args.media_root:
            parser.error('--arm64 需要 --arm64-source-bundle 和 --media-root')
        sys.path.insert(0, str(ROOT))
        from scripts.build_arm64_dependencies import build
        build(ROOT, args.output.resolve(), (args.manifest or ROOT/'scripts/h3-arm64-dependencies.json').resolve(),
              args.version or '20261120-n1x-py313-cu134-3', args.repo, args.arm64_source_bundle.resolve(), args.media_root.resolve())
    elif args.minimax_image:
        build_minimax_image(args.output.resolve(),args.manifest or ROOT/'scripts/minimax-image-dependencies.json',args.version or '20261114-minimax-image-1',args.repo)
    elif args.workflow_source:
        build_workflow(args.output.resolve(), (args.manifest or ROOT / 'scripts/workflow-dependencies.json').resolve(),
                       args.version or '20261031-workflow-2', args.repo, args.workflow_source.resolve(), base_version)
    elif args.moss:
        if not args.comfy_dir or not args.package_site:
            parser.error('--moss 需要 --comfy-dir 和 --package-site')
        sys.path.insert(0, str(ROOT))
        from scripts.build_moss_dependencies import build
        build(args.output.resolve(), args.manifest or ROOT/'scripts/moss-dependencies.json',
              args.version or '20261101-moss-3', args.repo, args.comfy_dir, args.package_site,
              args.additional_package_site, args.node_source, base_version)
    elif args.launcher_only:
        if not args.sam_archive:
            parser.error('--launcher-only 需要 --sam-archive')
        build_launcher(args.output.resolve(), (args.manifest or ROOT / 'scripts/launcher-dependencies.json').resolve(),
                       args.version or '20261020-launcher-1', args.repo, args.sam_archive.resolve())
    elif args.linux:
        sys.path.insert(0,str(ROOT))
        from scripts.build_linux_dependencies import build
        build(args.output.resolve(),(args.manifest or ROOT/'scripts/h3-linux-dependencies.json').resolve(),
              args.version or '20261018-linux-1',args.repo,args.comfy_dir or Path('/root/minimax-comfy'),args.package_site)
    elif args.background_only:
        build_background(args.output.resolve(), (args.manifest or ROOT / 'scripts/qwen21-background-dependencies.json').resolve(),
                         args.version or BACKGROUND_VERSION, args.repo)
    else:
        main(args.output.resolve(), (args.manifest or ROOT / 'scripts/qwen21-dependencies.json').resolve(), args.version or VERSION, args.repo,
             args.comfy_dir.resolve() if args.comfy_dir else None,
             args.package_site.resolve() if args.package_site else None, args.additional_package_site, args.vsa, args.profile)
