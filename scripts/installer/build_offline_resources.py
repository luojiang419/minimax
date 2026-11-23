"""从已提交兼容快照和本机资源构建独立离线补齐包；不上传、不修改当前安装。"""
from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
EXCLUDED = {'.git', '.github', '__pycache__', '.pytest_cache', '.cache', '.env',
            'node_modules', 'direct_url.json'}
SNAPSHOT_FILES = (
    'desktop-workbench/src-tauri/tauri.conf.json', 'scripts/download_h3_models.py',
    'app/clone_control_runtime.py', 'scripts/h3-models.json', 'scripts/h3-vsa-models.json',
    'scripts/h3-dependencies.json', 'scripts/qwen21-dependencies.json', 'scripts/qwen21-models.json',
    'scripts/clone-models.json', 'scripts/vosr2-models.json', 'scripts/qwen21-background-model.json',
    'scripts/qwen21-background-dependencies.json', 'scripts/launcher-dependencies.json',
)


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def relative_path(value: str) -> str:
    value = value.replace('\\', '/')
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(p in {'', '.', '..'} for p in value.split('/')) or any(c in value for c in ':"\r\n{}'):
        raise ValueError('非法资源路径：' + value)
    return path.as_posix()


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def export_snapshot(root: Path, revision: str, destination: Path) -> str:
    commit = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--verify', revision + '^{commit}'], text=True).strip()
    for name in SNAPSHOT_FILES:
        data = subprocess.check_output(['git', '-C', str(root), 'show', f'{commit}:{name}'])
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return commit


def constants(path: Path) -> dict:
    result = {}
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                result[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                pass
    return result


def model_catalog(source: Path, profile='complete') -> dict[str, dict]:
    result = {}
    for name in ('h3-models', 'qwen21-models') if profile == 'complete' else ('h3-models',):
        for path, spec in read(source / f'scripts/{name}.json')['models'].items():
            result['vendor/ComfyUI/models/' + relative_path(path)] = spec
    vsa = read(source / 'scripts/h3-vsa-models.json')
    result['vendor/ComfyUI/models/diffusion_models/' + relative_path(vsa['filename'])] = vsa
    control = constants(source / 'app/clone_control_runtime.py')
    result['vendor/ComfyUI/models/controlnet/' + control['MODEL_NAME']] = {
        'size': control['MODEL_SIZE'], 'sha256': control['MODEL_SHA256']}
    if profile == 'complete':
        for name, prefix, key in (('clone-models', 'models/clone/', 'models'),
                                  ('vosr2-models', 'models/clone/upscale/VOSR2/', 'models'),
                                  ('qwen21-background-model', 'models/image-background/BiRefNet/', 'files')):
            for path, spec in read(source / f'scripts/{name}.json')[key].items():
                result[prefix + relative_path(path)] = spec
        extra = constants(source / 'scripts/download_h3_models.py')
        for prefix, folder in (('NSFW', 'loras'), ('NAUGHTYTIMES', 'loras'), ('HERETIC', 'text_encoders')):
            result[f'vendor/ComfyUI/models/{folder}/' + extra[prefix + '_FILENAME']] = {
                'size': extra[prefix + '_SIZE'], 'sha256': extra[prefix + '_SHA256']}
    return result


class Payload:
    def __init__(self):
        self.files = {}

    def add(self, source: Path, target: str, model=False, expected=None):
        target = relative_path(target)
        if source.is_symlink() or source.is_junction() or not source.is_file():
            raise ValueError('缺少本地资源或资源是链接：' + str(source))
        size = source.stat().st_size
        if expected and size != expected['size']:
            raise ValueError('本地资源大小不匹配：' + str(source))
        self.files[target.casefold()] = {'source': str(source.resolve()), 'path': target,
                                        'size': size, 'model': model, **({'sha256': expected['sha256']} if expected else {})}

    def tree(self, source: Path, target: str, omitted=()):
        if not source.is_dir() or source.is_symlink() or source.is_junction():
            raise ValueError('缺少本地资源目录或目录是链接：' + str(source))
        for directory, dirs, files in os.walk(source, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDED and d not in omitted
                             and not d.startswith(('.env', '__editable__')))
            for d in dirs:
                child = Path(directory) / d
                if child.is_symlink() or child.is_junction():
                    raise ValueError('运行环境不能包含目录连接：' + str(child))
            for name in sorted(files):
                if name in EXCLUDED or name.endswith(('.pyc', '.pyo', '.log', '.part')) or name.startswith(('.env', '__editable__')):
                    continue
                file = Path(directory) / name
                if file.suffix == '.pth' and ('__editable__' in file.read_text(errors='replace') or name == 'minimax_full_environment.pth'):
                    continue
                self.add(file, target + '/' + file.relative_to(source).as_posix())

    def generated(self, stage: Path, target: str, value):
        file = stage / 'generated' / relative_path(target)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value if isinstance(value, str) else json.dumps(value), encoding='utf-8')
        self.add(file, target)

    def verify(self, cache: Path):
        saved = read(cache) if cache.is_file() else {}
        verified = {}
        for index, file in enumerate(self.files.values()):
            path = Path(file['source'])
            stat = path.stat()
            key = str(path)
            identity = [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]
            previous = saved.get(key, {})
            sha = previous.get('sha256') if previous.get('identity') == identity else None
            if sha is None:
                sha = digest(path)
            if file.get('sha256') and file['sha256'] != sha:
                raise ValueError('本地资源 SHA-256 不匹配：' + key)
            file['sha256'] = sha
            verified[key] = {'identity': identity, 'sha256': sha}
            if file['model'] or index % 2000 == 0:
                print(f'[{index + 1}/{len(self.files)}] 已验证 {file["path"]}', flush=True)
        write(cache, verified)


def extract_verified(archive: Path, spec: dict, destination: Path) -> Path:
    if not archive.is_file() or archive.stat().st_size != spec['size'] or digest(archive) != spec['sha256']:
        raise ValueError('离线依赖 ZIP 缺失或校验失败：' + str(archive))
    with zipfile.ZipFile(archive) as bundle:
        for entry in bundle.infolist():
            if entry.is_dir():
                continue
            relative = relative_path(entry.filename)
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('依赖 ZIP 包含符号链接')
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(entry) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output, 4 * 1024**2)
    for relative, sha in spec.get('files', {}).items():
        path = destination / relative_path(relative)
        if not path.is_file() or digest(path) != sha:
            raise ValueError('离线依赖逐文件校验失败：' + relative)
    return destination


def find_archive(root: Path, spec: dict, candidates=()) -> Path:
    paths = [root / p for p in candidates]
    for url in spec.get('urls', []):
        name = url.rsplit('/', 1)[-1]
        version = spec.get('version')
        paths += list((root / 'release/h3-deps').glob('*/' + name))
        if version:
            paths += list((root / 'outputs/runtime').glob('*/' + version + '/' + name))
    for path in paths:
        if path.is_file() and path.stat().st_size == spec['size'] and digest(path) == spec['sha256']:
            return path
    raise ValueError('缺少校验匹配的本地依赖 ZIP：' + str(spec.get('urls', candidates)))


def collect_runtime(root: Path, snapshot: Path, stage: Path, payload: Payload, python: Path, profile: str):
    probe = subprocess.check_output([str(python), '-I', '-c',
        'import sys,json,torch; print(json.dumps(dict(base=sys.base_prefix,version=list(sys.version_info[:2]),'
        'torch=torch.__version__,cuda=torch.version.cuda,arch=torch.cuda.get_arch_list())))'], text=True)
    environment = json.loads(probe.strip().splitlines()[-1])
    if environment['version'] != [3, 12] or not {'sm_75', 'sm_80', 'sm_86', 'sm_120'} <= set(environment['arch']):
        raise ValueError('需要 Python 3.12 和覆盖 RTX 20 至 50 系的 PyTorch CUDA 运行时')
    base = Path(environment['base'])
    for name in ('DLLs', 'Lib', 'include', 'libs', 'tcl'):
        payload.tree(base / name, 'runtime/python/' + name, omitted=('site-packages',) if name == 'Lib' else ())
    for pattern in ('python*.exe', '*.dll', 'LICENSE.txt'):
        for path in base.glob(pattern):
            payload.add(path, 'runtime/python/' + path.name)
    packages = python.parent.parent / 'Lib/site-packages'
    payload.tree(packages, 'runtime/python/Lib/site-packages')
    payload.tree(root / 'vendor/ComfyUI', 'vendor/ComfyUI', omitted=('custom_nodes', 'models', 'input', 'output', 'temp', 'user', 'tests', 'tests-unit', '.ci'))
    ffmpeg = Path(shutil.which('ffmpeg') or '')
    ffmpeg = Path(r'C:\ProgramData\chocolatey\lib\ffmpeg\tools\ffmpeg\bin') if ffmpeg.name.lower() != 'ffmpeg.exe' else ffmpeg.parent
    # Chocolatey shims are not relocatable runtime binaries.
    if 'chocolatey/bin' in ffmpeg.as_posix().lower():
        ffmpeg = Path(r'C:\ProgramData\chocolatey\lib\ffmpeg\tools\ffmpeg\bin')
    for name in ('ffmpeg.exe', 'ffprobe.exe'):
        payload.add(ffmpeg / name, 'runtime/ffmpeg/' + name)
    if (ffmpeg.parent / 'LICENSE').is_file():
        payload.add(ffmpeg.parent / 'LICENSE', 'runtime/ffmpeg/LICENSE')
    dependency = read(snapshot / 'scripts/h3-dependencies.json')
    if 'h3-turing-fp32-fallback' not in dependency['features']:
        raise ValueError('快照缺少已验证的 RTX 20 系兼容补丁')
    for key, name in (('nodes', 'h3-nodes.zip'), ('backend', 'h3-backend-win-py312.zip')):
        archive = find_archive(root, dependency[key], [f'release/h3-deps/{dependency["version"]}/{name}'])
        directory = extract_verified(archive, dependency[key], stage / key)
        if key == 'nodes':
            payload.tree(directory, 'vendor/ComfyUI')
        else:
            payload.tree(directory / 'comfy', 'vendor/ComfyUI')
            target = 'outputs/runtime/h3-python/' + dependency['version']
            payload.tree(directory / 'python', target)
            payload.generated(stage, target + '/ready.json', {'sha256': dependency[key]['sha256']})
    payload.generated(stage, 'outputs/runtime/qwen-compat-active.json', {'version': dependency['version']})
    if profile == 'complete':
        launcher = read(snapshot / 'scripts/launcher-dependencies.json')
        archive = find_archive(root, launcher['archive'])
        directory = extract_verified(archive, launcher['archive'], stage / 'launcher')
        target = 'outputs/runtime/launcher-python/' + launcher['version']
        payload.tree(directory / 'python', target)
        line = "import sys, os, site; p=os.path.normpath(os.path.join(sys.prefix, '..', '..', 'outputs', 'runtime', 'launcher-python', %r)); site.addsitedir(p); sys.path.insert(0, p)\n" % launcher['version']
        payload.generated(stage, 'runtime/python/Lib/site-packages/minimax_full_environment.pth', line)
        background = read(snapshot / 'scripts/qwen21-background-dependencies.json')
        archive = find_archive(root, background['archive'], [f'outputs/runtime/image-background-downloads/{background["version"]}/dependencies.zip'])
        directory = extract_verified(archive, background['archive'], stage / 'background')
        payload.tree(directory / 'python', 'outputs/runtime/image-background-python/' + background['version'])
        clone = read(snapshot / 'scripts/clone-models.json')
        quality = clone['quality_python_dependencies']
        archive = find_archive(root, quality, ['outputs/runtime/clone-quality-downloads/clone-quality-python-1.0.0-win-py312.zip'])
        directory = extract_verified(archive, quality, stage / 'quality')
        target = 'outputs/runtime/clone-quality-pydeps/' + quality['version']
        payload.tree(directory, target)
        payload.generated(stage, target + '/ready.json', {'version': quality['version'], 'sha256': quality['sha256']})
        tracking = clone['tracking_python_source']
        target = 'outputs/runtime/clone-tracking-python/' + tracking['version']
        payload.tree(stage / 'launcher/python/sam2', target + '/' + tracking['root'] + '/sam2')
        payload.generated(stage, target + '/ready.json', {'version': tracking['version'], 'sha256': tracking['sha256']})
        payload.tree(root / 'vendor/clone-llama', 'vendor/clone-llama')
        payload.generated(stage, 'vendor/clone-llama/ready.json', {'release': clone['llama_release']})
    for path in sorted((snapshot / 'scripts').glob('*.json')):
        payload.add(path, 'scripts/' + path.name)
    for name in ('tools/clone_depth', 'tools/image_background', 'third_party/video-depth-anything',
                 'third_party/h3-fun-control', 'third_party/qwen-image21'):
        payload.tree(root / name, name)
    for folder in (HERE / 'model-notices',):
        payload.tree(folder, 'outputs/offline-resources/licenses')
    return environment


class MediaWriter:
    """固定大小介质分卷；索引支持单个模型跨卷与 ZIP64 随机读取。"""
    def __init__(self, output: Path, limit=2_000_000_000, prefix='MiniMax-H3-Offline-Resources'):
        self.output, self.limit, self.prefix = output, limit, prefix
        self.stream = None
        self.volumes = []
        self.hash = None

    def close_volume(self):
        if self.stream:
            self.stream.close()
            self.volumes[-1]['sha256'] = self.hash.hexdigest()
            self.stream = None

    def add(self, source: Path, expected: str):
        size, parts, sha = source.stat().st_size, [], hashlib.sha256()
        with source.open('rb') as input_file:
            remaining = size
            while remaining:
                if self.stream is None or self.volumes[-1]['size'] >= self.limit:
                    self.close_volume()
                    name = f'{self.prefix}-{len(self.volumes) + 1:03d}.bin'
                    self.stream = (self.output / name).open('xb')
                    self.hash = hashlib.sha256()
                    self.volumes.append({'name': name, 'size': 0})
                volume = self.volumes[-1]
                length = min(remaining, self.limit - volume['size'])
                parts.append({'name': volume['name'], 'offset': volume['size'], 'size': length})
                left = length
                while left:
                    block = input_file.read(min(left, 4 * 1024**2))
                    if not block:
                        raise ValueError('打包时资源长度发生变化：' + str(source))
                    self.stream.write(block)
                    self.hash.update(block)
                    sha.update(block)
                    left -= len(block)
                volume['size'] += length
                remaining -= length
        if sha.hexdigest() != expected:
            raise ValueError('打包过程中资源发生变化：' + str(source))
        return {'size': size, 'sha256': expected, 'parts': parts}


def compile_native(output: Path, manifest: Path, vc: Path, preview=False):
    launcher = HERE / 'launcher'
    exe = output / ('Offline-Preview.exe' if preview else 'MiniMax-H3-Offline-Installer.exe')
    csc = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    sources = ['OfflineEngine.cs', 'OfflineProgram.cs', 'LauncherForm.cs', 'FeatureDialog.cs', 'StudioControls.cs', 'SvgMotion.cs']
    command = [str(csc), '/nologo', '/target:exe' if preview else '/target:winexe', '/platform:x64', '/optimize+', '/utf8output',
               '/define:OFFLINE_RESOURCES', '/out:' + str(exe),
               '/win32manifest:' + str(launcher / 'app.manifest'),
               '/win32icon:' + str(ROOT / 'desktop-workbench/src-tauri/icons/icon.ico')]
    for source, name in ((manifest, 'offline.json.gz'), (HERE / 'offline-resource-guard.ps1', 'offline-guard.ps1'),
                         (HERE / 'verify_offline_resources.py', 'offline-verify.py'), (vc, 'vc_redist.exe'),
                         (launcher / 'assets/creation-flow.svg', 'creation-flow.svg'),
                         (launcher / 'assets/celebration.svg', 'celebration.svg'),
                         (launcher / 'assets/disk-local.png', 'disk-local.png'),
                         (ROOT / 'desktop-workbench/src-tauri/icons/128x128.png', 'brand.png')):
        command.append('/resource:' + str(source) + ',' + name)
    command += ['/reference:' + name + '.dll' for name in ('System.Windows.Forms', 'System.Drawing', 'System.Web.Extensions',
                'System.IO.Compression', 'System.IO.Compression.FileSystem', 'System.Xml.Linq', 'Accessibility')]
    command += [str(launcher / name) for name in sources]
    if preview:
        command += ['/main:MiniMaxBootstrap.OfflineHarness', str(launcher / 'OfflineHarness.cs')]
    subprocess.run(command, check=True)
    return exe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--revision', default='HEAD', help='必须包含已提交的完整 Turing 兼容快照')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python', type=Path)
    parser.add_argument('--vc-redist', type=Path, help='本地 Microsoft vc_redist.x64.exe；省略时构建端从微软下载')
    parser.add_argument('--profile', choices=('h3', 'complete'), default='complete')
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    root, output = args.root.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if list(output.glob('*.exe')) or list(output.glob('*.bin')):
        raise ValueError('输出目录已包含交付包，请使用新目录，避免覆盖既有分卷')
    stage = output / 'build'
    if stage.exists():
        raise ValueError('构建目录已存在，请使用新输出目录，防止旧暂存混入')
    stage.mkdir()
    snapshot = stage / 'snapshot'
    commit = export_snapshot(root, args.revision, snapshot)
    version = read(snapshot / 'desktop-workbench/src-tauri/tauri.conf.json')['version']
    models = model_catalog(snapshot, args.profile)
    # Fail before expensive hashing when local resources are incomplete.
    missing = [path for path, spec in models.items() if not (root / path).is_file() or (root / path).stat().st_size != spec['size']]
    if missing:
        raise ValueError('请先补齐构建端模型：\n' + '\n'.join(missing))
    payload = Payload()
    for path, spec in models.items():
        payload.add(root / path, path, model=True, expected=spec)
    environment = collect_runtime(root, snapshot, stage, payload,
                                  (args.python or root / '.venv/Scripts/python.exe').resolve(), args.profile)
    vc = args.vc_redist
    if vc is None:
        vc = stage / 'vc_redist.x64.exe'
        print('正在准备离线 Microsoft VC++ 安装程序（仅构建端联网）', flush=True)
        with urllib.request.urlopen('https://aka.ms/vc14/vc_redist.x64.exe', timeout=60) as response, vc.open('wb') as stream:
            shutil.copyfileobj(response, stream)
    vc = vc.resolve()
    # Use a parameter, never interpolate a path into PowerShell source.
    signature = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
        str(HERE / 'verify_microsoft_signature.ps1'), '-Path', str(vc)], check=False)
    if signature.returncode:
        raise ValueError('Microsoft VC++ 安装程序签名无效')
    payload.verify(root / '.tmp/offline-resource-hash-cache.json')
    files = list(payload.files.values())
    manifest = {'schema': 1, 'application_version': version, 'source_commit': commit,
                'profile': args.profile, 'environment': environment,
                'dependency_version': read(snapshot / 'scripts/h3-dependencies.json')['version'],
                'files': [{k: v for k, v in file.items() if k != 'source'} for file in files]}
    manifest_path = stage / 'offline-manifest.json'
    write(manifest_path, manifest)
    write(stage / 'payload-sources.json', files)
    receipt = {'schema': 1, 'source_commit': commit, 'application_version': version,
               'profile': args.profile, 'environment': environment, 'manifest_sha256': digest(manifest_path),
               'model_count': len(models), 'model_bytes': sum(m['size'] for m in models.values()),
               'payload_bytes': sum(f['size'] for f in files), 'files': len(files),
               'vc_redist_sha256': digest(vc), 'built': False}
    write(output / 'offline-build-receipt.json', receipt)
    shutil.copyfile(manifest_path, output / 'offline-manifest.json')
    shutil.copyfile(HERE / '离线模型包使用说明.txt', output / '使用说明.txt')
    if args.prepare_only:
        print(json.dumps(receipt, ensure_ascii=False), flush=True)
        return
    free = shutil.disk_usage(output).free
    if free < receipt['payload_bytes'] + 2 * 1024**3:
        raise ValueError('输出盘剩余空间不足，无法写入完整离线分卷')
    package(output, stage, files, manifest, vc, receipt)


def feature_for(path):
    if path.startswith('models/image-background/'):
        return 'background'
    if path.startswith('models/clone/') or '/controlnet/' in path:
        return 'clone'
    if 'minimax_h3_ref2va_pruned' in path:
        return 'reference'
    if any(name in path for name in ('qwen-image-2.1', 'qwen3vl_8b_int8', 'qwen_image_2.1_vae')):
        return 'image'
    return 'h3'


def package(output: Path, stage: Path, files: list, manifest: dict, vc: Path, receipt: dict):
    runtime_zip = stage / 'runtime.zip'
    print('正在压缩便携运行环境（不压缩大型模型）', flush=True)
    with zipfile.ZipFile(runtime_zip, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
        for index, file in enumerate(f for f in files if not f['model']):
            archive.write(file['source'], file['path'])
            if index % 10000 == 0:
                print('已压缩环境文件：' + str(index), flush=True)
    writer = MediaWriter(output)
    manifest.update(schema=3, version=manifest['application_version'], models=[],
                    runtimeBytes=sum(f['size'] for f in files if not f['model']), supplementalBytes=0,
                    vc_sha256=digest(vc))
    try:
        manifest['runtimeArchive'] = writer.add(runtime_zip, digest(runtime_zip))
        for file in (f for f in files if f['model']):
            print('正在写入离线模型：' + file['path'], flush=True)
            model = writer.add(Path(file['source']), file['sha256'])
            feature = feature_for(file['path']) if manifest['profile'] == 'complete' else ('reference' if 'minimax_h3_ref2va_pruned' in file['path'] else 'h3')
            model.update(path=file['path'], feature=feature)
            manifest['models'].append(model)
    finally:
        writer.close_volume()
    manifest['volumes'] = writer.volumes
    write(output / 'offline-manifest.json', manifest)
    embedded = stage / 'offline.json.gz'
    with gzip.open(embedded, 'wb', compresslevel=9) as stream:
        stream.write(json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    exe = compile_native(output, embedded, vc)
    receipt['delivery'] = [*writer.volumes, {'name': exe.name, 'size': exe.stat().st_size, 'sha256': digest(exe)}]
    receipt['manifest_sha256'] = digest(output / 'offline-manifest.json')
    receipt['installer_sources'] = {name: digest(HERE / name) for name in (
        'build_offline_resources.py', 'offline-resource-guard.ps1', 'verify_offline_resources.py',
        'launcher/OfflineEngine.cs', 'launcher/OfflineProgram.cs', 'launcher/LauncherForm.cs', 'launcher/FeatureDialog.cs')}
    receipt['built'] = True
    write(output / 'offline-build-receipt.json', receipt)
    (output / 'SHA256SUMS.txt').write_text('\n'.join(f'{f["sha256"]}  {f["name"]}' for f in receipt['delivery']) + '\n', encoding='utf-8')
    print(json.dumps(receipt, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
