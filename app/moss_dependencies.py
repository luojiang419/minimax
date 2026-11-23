"""MOSS 独立兼容快照：魔塔完整包、逐文件校验及跨版本补齐；不携带权重或 PyTorch。"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .clone_depth_runtime import download_verified, safe_extract
from .process_lock import InterProcessLock
from .workflow_dependencies import _hash_file

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'scripts/moss-dependencies.json'


def load(root=ROOT):
    data = json.loads((Path(root)/MANIFEST).read_text(encoding='utf-8'))
    if (data.get('schema') != 1 or data.get('feature') != 'moss' or data.get('python') != '3.12'
            or data.get('platform') != 'win_amd64' or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', data.get('version', ''))):
        raise ValueError('MOSS 独立依赖清单格式无效')
    archive = data['archive']
    required = {'backend/main.py', 'backend/comfy/text_encoders/moss_image.py', 'python_packages/comfy_kitchen/__init__.py',
                'custom_nodes/ComfyUI-SeedVR2_VideoUpscaler/src/interfaces/video_upscaler.py'}
    if not required.issubset(archive['files']) or not archive.get('urls'):
        raise ValueError('MOSS 清单必须包含完整后端、编码器、节点及 Python 快照')
    if not isinstance(archive.get('size'), int) or archive['size'] <= 0 or not re.fullmatch('[0-9a-f]{64}', archive.get('sha256', '')):
        raise ValueError('MOSS 依赖缺少完整性信息')
    for url in archive['urls']:
        if not url.startswith('https://modelscope.cn/models/') or f'/resolve/master/h3-deps/{data["version"]}/' not in url:
            raise ValueError('MOSS 依赖必须使用不可变版本魔塔地址')
    for name, digest in archive['files'].items():
        path = Path(name)
        if (not name.startswith(('backend/', 'python_packages/', 'custom_nodes/')) or ':' in name or '\\' in name
                or any(part in {'..', '.git', '__pycache__', 'node_modules', '.env'} for part in path.parts) or not re.fullmatch('[0-9a-f]{64}', digest)
                or path.suffix.lower() in {'.safetensors', '.gguf', '.pth', '.pt', '.ckpt', '.zip', '.whl'}
                or name.startswith(('python_packages/torch/', 'python_packages/torchvision/'))):
            raise ValueError('MOSS 依赖路径非法或夹带权重/PyTorch')
    return data


def destination(root=ROOT, manifest=None):
    return Path(root)/'outputs/runtime/moss-runtime'/(manifest or load(root))['version']


def valid(directory, manifest):
    try:
        for name, digest in manifest['archive']['files'].items():
            path = Path(directory)/name
            stat = path.stat()
            if not path.is_file() or _hash_file(str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != digest:
                return False
        return True
    except OSError:
        return False


def resource(root=ROOT):
    manifest = load(root)
    spec = manifest['archive']
    return {'id': 'moss-runtime', 'name': 'MOSS 独立后端、节点与 Python 依赖', 'family': '通用', 'category': '节点依赖',
            'kind': 'moss-runtime', 'version': manifest['version'], 'filename': spec['name'], 'category_dir': 'moss-runtime',
            'path': str(destination(root, manifest)), 'bytes': spec['size'], 'sha256': spec['sha256'], 'urls': spec['urls'],
            'source': '魔塔', 'note': '仅选用 MOSS 时补齐，保留原 H3 环境；不包含模型或完整 Python/PyTorch'}


def prepare(root=ROOT, emit=lambda *_: None, canceled=lambda: False):
    root = Path(root)
    manifest = load(root)
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 12):
        raise ValueError('此 MOSS 独立环境仅适用于 Windows x64 Python 3.12')
    target = destination(root, manifest)
    with InterProcessLock(root/'outputs/runtime/moss-dependencies.lock', 1200):
        if valid(target, manifest):
            emit(100, 'MOSS 独立环境已完整校验')
            return target
        archive = root/'outputs/runtime/moss-downloads'/manifest['version']/manifest['archive']['name']
        archive = download_verified(manifest['archive']['urls'], archive, manifest['archive'], emit, canceled)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='moss-install-', dir=target.parent) as temporary:
            staging = Path(temporary)
            assert staging.resolve().is_relative_to(target.parent.resolve())
            safe_extract(archive, staging, emit, canceled)
            if not valid(staging, manifest):
                raise ValueError('MOSS 解压完整性校验失败，未应用')
            for name in manifest['archive']['files']:
                if canceled():
                    raise InterruptedError('MOSS 依赖补齐已暂停')
                installed = target/name
                installed.parent.mkdir(parents=True, exist_ok=True)
                pending = installed.with_name(installed.name+'.installing')
                shutil.copy2(staging/name, pending)
                pending.replace(installed)
        if not valid(target, manifest):
            raise ValueError('MOSS 环境校验失败，请重新补齐')
        emit(100, 'MOSS 独立兼容环境已就绪')
        return target


def default_profile(root=ROOT, *, verify_integrity=True):
    root = Path(root)
    manifest = load(root)
    folder = destination(root, manifest)
    if verify_integrity:
        installed = valid(folder, manifest)
    else:
        installed = (folder/'custom_nodes').is_dir() and all((folder/name).is_file() for name in (
            'backend/main.py', 'backend/comfy/text_encoders/moss_image.py',
            'python_packages/comfy_kitchen/__init__.py',
        ))
    if not installed:
        raise ValueError('缺少完整 MOSS 兼容环境，请在资源中心点击补齐资源')
    from .config import COMFY_DIR
    return {'schema': 1, 'version': manifest['version'], 'port': 18193, 'python': str(root/'runtime/python/python.exe'),
            'backend': str(folder/'backend'), 'python_packages': str(folder/'python_packages'), 'models': str(COMFY_DIR/'models'),
            'custom_nodes': [str(path) for path in (folder/'custom_nodes').iterdir() if path.is_dir()],
            'extra_python_paths': [str(root/'outputs/runtime/h3-python'/manifest['base_dependency_version'])]
                if manifest.get('base_dependency_version') else [], 'backend_commit': manifest['backend_commit']}


def verify_remote(root=ROOT):
    from scripts.installer.check_h3_release import _request, verify_remote_asset
    manifest = load(root)
    url = manifest['archive']['urls'][0].rsplit('/', 1)[0]+'/moss-dependencies.json'
    with _request(url) as response:
        remote = json.loads(response.read(8*1024*1024))
    if remote != manifest:
        raise ValueError('公开 MOSS 清单与构建不一致，禁止发布工作台更新')
    verify_remote_asset(manifest['archive'])
    return {'version': manifest['version'], 'archive_verified': True, 'manifest_matches': True}


def publish(root, directory, repo):
    from scripts.installer.check_h3_release import _request, verify_remote_asset
    import urllib.error
    root = Path(root); manifest = load(root)
    prefix = manifest['archive']['urls'][0].rsplit('/', 1)[0]
    url = prefix+'/moss-dependencies.json'
    try:
        with _request(url) as response:
            existing = json.loads(response.read(8*1024*1024))
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        existing = None
    if existing is not None:
        if existing != manifest:
            raise ValueError('已发布的 MOSS 版本不可覆盖，请使用新依赖版本')
        return verify_remote(root)
    from .clone_depth_runtime import matches
    path = Path(directory)/manifest['archive']['name']
    if not matches(path, manifest['archive'], verify_hash=True):
        raise ValueError('本地 MOSS 依赖包与清单不一致，停止发布')
    for source, remote_name in [(path, path.name), (root/MANIFEST, 'moss-dependencies.json')]:
        if source == path and verify_remote_asset(manifest['archive'], allow_missing=True):
            continue
        subprocess.run(['modelscope', 'upload', repo, str(source), f'h3-deps/{manifest["version"]}/{remote_name}',
                        '--repo-type', 'model', '--endpoint', 'https://modelscope.cn'], check=True)
    return verify_remote(root)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--publish', action='store_true')
    parser.add_argument('--bundle-dir', type=Path)
    parser.add_argument('--repo', default='jiangjiang419/minimaxh3')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = publish(args.root, args.bundle_dir, args.repo) if args.publish else verify_remote(args.root)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
