"""可选工作流的版本化节点和 Python 补充包；仅选择补齐时下载。"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

from .clone_depth_runtime import download_verified, safe_extract
from .process_lock import InterProcessLock
from .python_runtime import windows_x64_python

MANIFEST = 'scripts/workflow-dependencies.json'
RESOURCE_ID = 'workflow-runtime'


def validate_manifest(data):
    if data.get('schema') != 1 or data.get('feature') != 'workflow':
        raise ValueError('扩展工作流依赖清单格式无效')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', data.get('version', '')):
        raise ValueError('扩展工作流依赖版本无效')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', data.get('base_dependency_version', '')):
        raise ValueError('扩展工作流核心依赖版本无效')
    if data.get('python') != '3.12' or data.get('platform') != 'win_amd64':
        raise ValueError('扩展工作流依赖平台无效')
    spec = data['archive']
    if not isinstance(spec.get('size'), int) or spec['size'] <= 0 or not re.fullmatch(r'[0-9a-f]{64}', spec.get('sha256', '')):
        raise ValueError('扩展工作流依赖缺少完整性信息')
    if not spec.get('urls') or any(not url.startswith('https://modelscope.cn/models/') or
            f'/resolve/master/h3-deps/{data["version"]}/' not in url for url in spec['urls']):
        raise ValueError('扩展工作流依赖必须使用固定版本魔塔地址')
    files = spec.get('files', {})
    required = {'custom_nodes/rgthree-comfy/__init__.py', 'custom_nodes/ComfyUI_UltimateSDUpscale/__init__.py',
                'custom_nodes/ComfyUI-Florence2/__init__.py', 'python_packages/diffusers/__init__.py'}
    if not required.issubset(files):
        raise ValueError('扩展工作流依赖必须包含完整节点与 Python 快照')
    for name, digest in files.items():
        if (not name.startswith(('custom_nodes/', 'python_packages/')) or ':' in name or '\\' in name or
                '..' in name.split('/') or not re.fullmatch(r'[0-9a-f]{64}', digest)):
            raise ValueError('扩展工作流依赖文件路径或哈希无效')
        if name.startswith(('python_packages/torch/', 'python_packages/torchvision/')):
            raise ValueError('扩展工作流补充包不得替换基础 PyTorch')
    return data


def load_manifest(root):
    return validate_manifest(json.loads((Path(root) / MANIFEST).read_text(encoding='utf-8')))


def destination(root, manifest=None):
    manifest = manifest or load_manifest(root)
    return Path(root) / 'outputs/runtime/workflow-extensions' / manifest['version']


@lru_cache(maxsize=16384)
def _hash_file(name, size, mtime, ctime):
    digest = hashlib.sha256()
    with Path(name).open('rb') as source:
        for block in iter(lambda: source.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def valid_tree(directory, manifest):
    try:
        for name, digest in manifest['archive']['files'].items():
            path = directory / name
            stat = path.stat()
            if not path.is_file() or _hash_file(str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != digest:
                return False
        return True
    except OSError:
        return False


def resource(root):
    manifest = load_manifest(root)
    spec = manifest['archive']
    return {'id': RESOURCE_ID, 'name': '扩展工作流节点与 Python 依赖', 'family': '通用', 'category': '节点依赖',
            'kind': 'workflow-runtime', 'version': manifest['version'], 'filename': 'workflow-extensions-win-py312.zip',
            'category_dir': 'workflow-extensions', 'bytes': spec['size'], 'sha256': spec['sha256'], 'urls': spec['urls'],
            'source': '魔塔', 'path': str(destination(root, manifest)), 'note': '按需补齐，Qwen2.1 默认生成不下载此包'}


def prepare(root, emit=lambda *_: None, canceled=lambda: False):
    root = Path(root)
    manifest = load_manifest(root)
    if sys.version_info[:2] != (3, 12) or not windows_x64_python():
        raise ValueError('此扩展依赖包适用于 Windows x64 Python 3.12')
    target = destination(root, manifest)
    with InterProcessLock(root / 'outputs/runtime/workflow-dependencies.lock', 1200):
        if valid_tree(target, manifest):
            emit(100, '扩展工作流依赖已齐全')
            return target
        cache = root / 'outputs/runtime/workflow-downloads' / manifest['version'] / 'workflow-extensions-win-py312.zip'
        archive = download_verified(manifest['archive']['urls'], cache, manifest['archive'], emit, canceled)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='workflow-install-', dir=target.parent) as temporary:
            staging = Path(temporary)
            safe_extract(archive, staging, emit, canceled)
            if not valid_tree(staging, manifest):
                raise ValueError('扩展工作流依赖解压校验失败，未应用')
            for index, name in enumerate(manifest['archive']['files']):
                if canceled():
                    raise InterruptedError('下载已暂停')
                installed = target / name
                installed.parent.mkdir(parents=True, exist_ok=True)
                pending = installed.with_name(installed.name + '.installing')
                shutil.copy2(staging / name, pending)
                pending.replace(installed)
                if index % 100 == 0:
                    emit(100, f'正在安装扩展依赖 · {index + 1}/{len(manifest["archive"]["files"])}')
        if not valid_tree(target, manifest):
            raise ValueError('扩展工作流依赖安装校验失败，可重新补齐')
        emit(100, '扩展工作流依赖已就绪')
        return target
