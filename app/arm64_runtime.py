"""Windows NVIDIA ARM64 推理环境；工作台 API 可继续使用 x64 解释器。"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import struct
import sys
import zipfile
from pathlib import Path

CUSTOM_NODES = ('minimax_unbounded_scheduler', 'minimax_canvas_loader', 'h3_generation_diagnostics', 'minimax_external_models')


def launch_args():
    return ['--use-pytorch-cross-attention', '--disable-pinned-memory', '--disable-comfy-compiler',
            '--disable-all-custom-nodes', '--whitelist-custom-nodes', *CUSTOM_NODES]


def is_windows_arm64():
    machine = os.environ.get('PROCESSOR_ARCHITEW6432') or os.environ.get('PROCESSOR_ARCHITECTURE') or platform.machine()
    return sys.platform == 'win32' and machine.lower() in {'arm64', 'aarch64'}


def pe_machine(path):
    with Path(path).open('rb') as stream:
        if stream.read(2) != b'MZ':
            raise ValueError(f'不是 Windows 可执行文件：{path}')
        stream.seek(0x3c)
        offset = struct.unpack('<I', stream.read(4))[0]
        stream.seek(offset)
        if stream.read(4) != b'PE\0\0':
            raise ValueError(f'PE 文件头损坏：{path}')
        return struct.unpack('<H', stream.read(2))[0]


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def confined(root, relative):
    path = Path(relative)
    if path.is_absolute() or ':' in str(relative) or '..' in path.parts:
        raise ValueError('ARM64 清单包含非法路径')
    candidate = root / path
    for ancestor in (candidate, *candidate.parents):
        if ancestor.exists() and getattr(ancestor.lstat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('ARM64 路径包含重解析点')
        if ancestor == root:
            break
    target = candidate.resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError('ARM64 路径越过安装目录')
    return target


def active(root):
    root = Path(root).resolve()
    marker = root / 'config/h3-arm64-active.json'
    if not marker.exists():
        return None
    try:
        state = json.loads(marker.read_text(encoding='utf-8'))
        manifest = json.loads((root / 'scripts/h3-arm64-dependencies.json').read_text(encoding='utf-8'))
        if state['version'] != manifest['version'] or state['manifest_sha256'] != digest(root / 'scripts/h3-arm64-dependencies.json'):
            raise ValueError('激活记录与当前 ARM64 完整清单不匹配')
        if not is_windows_arm64():
            raise ValueError('ARM64 推理环境只能在 Windows ARM64 上启动')
        directory = confined(root, 'outputs/runtime/h3-arm64/' + manifest['version'])
        python = directory / 'standalone-env/python.exe'
        if pe_machine(python) != 0xaa64:
            raise ValueError('推理 Python 不是原生 ARM64')
        for name, spec in manifest['critical_files'].items():
            file = confined(directory, name)
            if not file.is_file() or file.stat().st_size != spec['size'] or digest(file) != spec['sha256']:
                raise ValueError('ARM64 关键文件缺失或损坏：' + name)
        return {'python': python, 'directory': directory, 'manifest': manifest}
    except (OSError, ValueError, KeyError, TypeError, struct.error) as error:
        raise RuntimeError('ARM64 环境需要修复，请重新运行创14修复安装器：' + str(error)) from error


def prepare_dependencies(root, comfy_dir, emit, before_install):
    """只恢复完整 ARM64 清单中的纯源码，不下载或安装 x64 覆盖层。"""
    runtime = active(root)
    if runtime is None:
        return None
    if Path(comfy_dir).resolve() != Path(root).resolve() / 'vendor/ComfyUI':
        raise RuntimeError('ARM64 修复仅管理当前安装目录的 vendor/ComfyUI，请检查自定义后端路径')
    spec = runtime['manifest']['support']
    missing = [name for name, value in spec['files'].items()
               if not (comfy_dir / name).is_file() or digest(comfy_dir / name) != value]
    if not missing:
        emit(100, '本地 H3 依赖已齐全')
        return False
    archive = runtime['directory'] / 'h3-arm64-support.zip'
    if not archive.is_file() or digest(archive) != spec['sha256']:
        raise RuntimeError('ARM64 后端修复资源缺失或损坏，请重新运行创14修复安装器')
    before_install()
    emit(0, '正在从本地 ARM64 完整清单恢复 H3 后端')
    with zipfile.ZipFile(archive) as source:
        # 先全部校验，再写入；不接收归档中的额外文件。
        for name in missing:
            if hashlib.sha256(source.read(name)).hexdigest() != spec['files'][name]:
                raise ValueError('ARM64 后端归档内容不匹配：' + name)
        for name in missing:
            target = confined(comfy_dir, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + '.arm64-installing')
            temporary.write_bytes(source.read(name))
            temporary.replace(target)
    emit(100, '本地 H3 依赖已齐全')
    return True


def backend_environment(env):
    env = dict(env)
    for name in ('PYTHONHOME', 'PYTHONPATH', 'VIRTUAL_ENV'):
        env.pop(name, None)
    env['PYTHONNOUSERSITE'] = '1'
    return env
