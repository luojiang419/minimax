"""Windows ARM64 完整快照、魔塔断点补齐及安装后自验。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from .arm64_runtime import confined, digest, is_windows_arm64
from .clone_depth_runtime import download_verified
from .process_lock import InterProcessLock

MANIFEST = 'scripts/h3-arm64-dependencies.json'


def assets(manifest):
    return [(f'asset-{index}', value) for index, value in enumerate(
        manifest['resources'] + manifest['wheels'] + [manifest['support']] + manifest['tools'])]


def validate(manifest):
    version = manifest.get('version', '')
    if (manifest.get('schema') != 1 or manifest.get('feature') != 'h3-arm64'
            or manifest.get('platform') != 'win_arm64' or manifest.get('python') != '3.13.12'
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', version)):
        raise ValueError('ARM64 完整依赖清单格式不正确')
    prefix = f'https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/h3-deps/{version}/'
    if manifest.get('manifest_url') != prefix + 'manifest.json':
        raise ValueError('ARM64 清单必须使用魔塔固定版本地址')
    names = set()
    for key, spec in assets(manifest):
        name = spec.get('name', '')
        if (not name or name in names or '\\' in name or ':' in name or name.startswith('/') or '..' in name.split('/')
                or type(spec.get('size')) is not int or spec['size'] <= 0
                or not re.fullmatch(r'[0-9a-f]{64}', spec.get('sha256', ''))
                or spec.get('urls') != [prefix + name]):
            raise ValueError('ARM64 资源路径、大小、SHA256或魔塔地址不正确：' + name)
        names.add(name)
    if len(manifest['resources']) != 2 or len(manifest['wheels']) != 2:
        raise ValueError('ARM64 环境分卷或原生兼容 wheels 不完整')
    required = {'standalone-env/python.exe', 'standalone-env/python313.dll',
                'standalone-env/Lib/site-packages/torch/_C.cp313-win_arm64.pyd',
                'standalone-env/Lib/site-packages/comfy_kitchen/backends/cuda/_C.abi3.pyd',
                'standalone-env/Lib/site-packages/comfy_aimdo/aimdo.dll'}
    if not required <= manifest.get('runtime_files', {}).keys() or not required <= manifest.get('critical_files', {}).keys():
        raise ValueError('ARM64 清单缺少原生 Python、PyTorch 或 CUDA 核心')
    if not {'tools/7z.exe', 'tools/7z.dll', 'tools/7zip-License.txt', 'tools/ffmpeg.exe', 'tools/ffprobe.exe'} <= names:
        raise ValueError('ARM64 缺少自动解包或媒体验收工具')
    if not {'main.py', 'comfy/ldm/minimax/model.py', 'comfy_extras/nodes_minimax_h3.py',
            'custom_nodes/minimax_unbounded_scheduler/__init__.py'} <= manifest['support']['files'].keys():
        raise ValueError('ARM64 缺少完整 H3 后端快照')
    for name, spec in manifest['runtime_files'].items():
        if (not name.startswith('standalone-env/') or ':' in name or '\\' in name or '..' in name.split('/')
                or type(spec.get('size')) is not int or spec['size'] < 0
                or not re.fullmatch(r'[0-9a-f]{64}', spec.get('sha256', ''))):
            raise ValueError('ARM64 运行时快照存在非法条目')
    for name, sha in manifest['support']['files'].items():
        if (name.startswith('/') or ':' in name or '\\' in name or '..' in name.split('/')
                or not re.fullmatch(r'[0-9a-f]{64}', sha)):
            raise ValueError('ARM64 后端快照存在非法条目')
    return manifest


def load(root):
    return validate(json.loads((Path(root) / MANIFEST).read_text(encoding='utf-8')))


def download_resources(root, manifest, emit=lambda *_: None):
    target = Path(root) / 'outputs/runtime/h3-arm64-downloads' / manifest['version']
    with InterProcessLock(target.parent / (manifest['version'] + '.lock'), timeout_seconds=1800):
        entries = assets(manifest)
        for index, (key, spec) in enumerate(entries):
            def progress(percent, message, index=index):
                emit(round((index * 100 + percent) / len(entries)), message)
            download_verified(spec['urls'], confined(target, spec['name']), spec, progress)
    return target


def ensure(root, emit=lambda *_: None, before_install=lambda: None, *, maintenance=False):
    if not is_windows_arm64():
        return False
    from scripts.repair_arm64 import validate_root
    root = validate_root(root)
    with InterProcessLock(root / 'outputs/runtime/h3-arm64-ensure.lock', timeout_seconds=3600):
        try:
            return _ensure(root, emit, before_install, maintenance=maintenance)
        except Exception as error:
            from scripts.repair_arm64 import atomic_json
            atomic_json(root / 'logs/arm64-auto-last-error.json', {'state': 'failed', 'error': str(error), 'ready': False})
            raise


def _ensure(root, emit, before_install, *, maintenance):
    manifest = load(root)
    from .arm64_runtime import active
    from scripts.repair_arm64 import repair, verify_environment, validate_root, preflight
    validate_root(root)
    state = None
    try:
        state = active(root)
        if state:
            verify_environment(state['directory'], manifest)
    except (OSError, ValueError, RuntimeError):
        state = None
    if state:
        from .arm64_runtime import prepare_dependencies
        try:
            return prepare_dependencies(root, root / 'vendor/ComfyUI', emit, before_install)
        except RuntimeError as error:
            if 'ARM64 后端修复资源缺失' not in str(error):
                raise
    # 不停止繁忙后端；调用方负责确认归属和空闲。
    before_install()
    preflight(root, maintenance=maintenance) if maintenance else preflight(root)
    emit(0, '正在为 ARM64 自动补齐完整运行环境和 H3 基础资源')
    cache = download_resources(root, manifest, emit)
    for name in ('ffmpeg.exe', 'ffprobe.exe'):
        destination = confined(root, 'runtime/ffmpeg/' + name)
        usable = False
        if destination.exists():
            try:
                subprocess.run([str(destination), '-version'], capture_output=True, timeout=20, check=True,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                usable = True
            except (OSError, subprocess.SubprocessError):
                pass
        if not usable:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                import uuid
                destination.rename(destination.with_name(destination.name + '.arm64-before-' + uuid.uuid4().hex[:8]))
            shutil.copy2(cache / 'tools' / name, destination)
    repair(root, cache, cache / 'tools/7z.exe', maintenance=maintenance, online=True, emit=emit)
    emit(100, 'ARM64 已完成实际 H3 视频生成与解码，环境已就绪')
    return True
