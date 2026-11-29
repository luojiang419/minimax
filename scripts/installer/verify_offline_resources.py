"""安装器用目标便携 Python 运行的离线自检；不下载、不加载大型模型。"""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import io
import json
import os
import socket
import subprocess
import sys
import time
import traceback
from pathlib import Path, PurePosixPath


def no_network(*args, **kwargs):
    raise RuntimeError('离线安装检查禁止联网；请使用完整离线资源包')


def safe_path(root: Path, relative: str) -> Path:
    if '\\' in relative or ':' in relative or PurePosixPath(relative).is_absolute() or '..' in relative.split('/'):
        raise ValueError('非法安装清单路径：' + relative)
    path = root / relative
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('资源路径超出工作台目录：' + relative)
    return path


def check_files(root: Path, manifest: dict):
    for item in manifest['files']:
        path = safe_path(root, item['path'])
        if not path.is_file() or path.stat().st_size != item['size']:
            raise RuntimeError('资源缺失或大小不完整：' + item['path'])
    # Only hash the small managed compatibility trees; models and base runtime
    # were verified in the installer's write loop before atomic replacement.
    installed_paths = {item['path'] for item in manifest['files']}
    image_manifest = root / 'scripts/minimax-image-dependencies.json'
    image = json.loads(image_manifest.read_text(encoding='utf-8')) if image_manifest.is_file() else {}
    for name in ('h3-dependencies.json', 'qwen21-dependencies.json'):
        dependency = json.loads((root / 'scripts' / name).read_text(encoding='utf-8'))
        if 'h3-turing-fp32-fallback' not in dependency['features']:
            raise RuntimeError('缺少 RTX 20 系兼容补丁')
        for group, prefix in (('nodes', ''), ('backend', 'comfy/')):
            for relative, expected in dependency[group]['files'].items():
                if relative.startswith(prefix):
                    if relative.startswith('custom_nodes/minimax_fasth3_vsa/') and 'vendor/ComfyUI/' + relative not in installed_paths:
                        continue
                    path = safe_path(root / 'vendor/ComfyUI', relative[len(prefix):])
                    expected = image.get('archive', {}).get('files', {}).get(relative[len(prefix):], expected)
                    with path.open('rb') as stream:
                        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                            raise RuntimeError('兼容节点/后端校验失败：' + relative)
    print('资源位置、大小和 RTX 20 系兼容节点检查通过', flush=True)


def check_environment(root: Path, manifest: dict):
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError('需要安装包配套的 Python 3.12')
    overlay = root / 'outputs/runtime/h3-python' / manifest['dependency_version']
    sys.path.insert(0, str(overlay))
    clone = json.loads((root / 'scripts/clone-models.json').read_text(encoding='utf-8')) if manifest['profile'] == 'complete' else {}
    tracking = clone.get('tracking_python_source')
    if tracking:
        sys.path.insert(0, str(root / 'outputs/runtime/clone-tracking-python' / tracking['version'] / tracking['root']))
    for name in ('fastapi', 'uvicorn', 'numpy', 'PIL', 'cv2', 'safetensors', 'torch',
                 'torchvision', 'torchaudio', 'transformers', 'sentencepiece', 'triton',
                 'sageattention', 'aiohttp', 'requests', 'einops', 'gguf', 'comfy_kitchen', 'comfy_aimdo'):
        importlib.import_module(name)
    import torch
    architectures = torch.cuda.get_arch_list()
    required = {'sm_75', 'sm_80', 'sm_86', 'sm_120'}
    if not required <= set(architectures):
        raise RuntimeError('PyTorch 运行时未覆盖 RTX 20 至 50 系：' + repr(architectures))
    if not torch.cuda.is_available():
        raise RuntimeError('没有可用 NVIDIA CUDA 显卡。请安装或更新 NVIDIA 显卡驱动，然后重新运行此离线包。')
    devices = []
    # A working card is enough on multi-GPU computers; report unusable cards.
    for index in range(torch.cuda.device_count()):
        try:
            tensor = torch.ones(16, device=f'cuda:{index}')
            if tensor.sum().item() != 16:
                raise RuntimeError('CUDA 小运算结果错误')
            capability = torch.cuda.get_device_capability(index)
            devices.append({'name': torch.cuda.get_device_name(index), 'capability': list(capability)})
        except Exception as error:
            print(f'显卡 {index} 检查失败：{error}', flush=True)
    if not devices:
        raise RuntimeError('CUDA 小运算失败，请检查 NVIDIA 驱动和显卡。')
    for tool in ('ffmpeg', 'ffprobe'):
        subprocess.run([str(root / 'runtime/ffmpeg' / f'{tool}.exe'), '-version'],
                       check=True, capture_output=True, timeout=30)
    if manifest['profile'] == 'complete':
        for name in ('hydra', 'iopath', 'spandrel', 'easydict', 'sam2.build_sam'):
            importlib.import_module(name)
        subprocess.run([str(root / 'vendor/clone-llama/llama-server.exe'), '--version'],
                       check=True, capture_output=True, timeout=60)
    elif manifest['profile'] == 'basic':
        importlib.import_module('spandrel')
    print('CUDA 小运算、Python 推理模块和媒体工具通过：' + repr(devices), flush=True)
    return {'torch': torch.__version__, 'cuda': torch.version.cuda, 'architectures': architectures, 'devices': devices}


def probe_existing(root: Path, spec: dict) -> dict:
    """只检测现有环境，返回需要修复的组件前缀；不改安装状态。"""
    overlay = root / 'outputs/runtime/h3-python' / spec['dependency_version']
    sys.path.insert(0, str(overlay))
    clone_manifest = root / 'scripts/clone-models.json'
    if spec.get('profile') == 'complete' and clone_manifest.is_file():
        tracking = json.loads(clone_manifest.read_text(encoding='utf-8')).get('tracking_python_source')
        if tracking:
            sys.path.insert(0, str(root / 'outputs/runtime/clone-tracking-python' / tracking['version'] / tracking['root']))
    modules = ['fastapi', 'uvicorn', 'numpy', 'PIL', 'cv2', 'safetensors', 'torch', 'torchvision',
               'torchaudio', 'transformers', 'sentencepiece', 'triton', 'sageattention', 'aiohttp',
               'requests', 'einops', 'gguf', 'comfy_kitchen', 'comfy_aimdo']
    if spec.get('profile') == 'complete':
        modules += ['hydra', 'iopath', 'spandrel', 'easydict', 'sam2.build_sam']
    elif spec.get('profile') == 'basic':
        modules += ['spandrel']
    aliases = {'PIL': ['PIL', 'pillow'], 'cv2': ['cv2', 'opencv'], 'hydra': ['hydra', 'hydra_core'],
               'torch': ['torch', 'torchgen', 'functorch', 'torchaudio', 'torchvision', 'triton', 'sageattention']}
    prefixes, errors = set(), {}
    bases = ['runtime/python/Lib/site-packages/', f'outputs/runtime/h3-python/{spec["dependency_version"]}/']
    launcher = root / 'scripts/launcher-dependencies.json'
    if launcher.is_file():
        try:
            version = json.loads(launcher.read_text(encoding='utf-8'))['version']
            bases.append(f'outputs/runtime/launcher-python/{version}/')
        except (ValueError, KeyError):
            pass
    def broken(name, error):
        errors[name] = str(error)
        for base in bases:
            for package in aliases.get(name, [name.split('.')[0]]):
                prefixes.add(base + package)
    if sys.version_info[:2] != (3, 12):
        prefixes.add('runtime/python/')
    for name in modules:
        try:
            importlib.import_module(name)
        except Exception as error:
            broken(name, error)
    hardware_error = ''
    torch = sys.modules.get('torch')
    if torch is not None and 'torch' not in errors:
        expected = spec.get('environment', {})
        if expected.get('torch') and torch.__version__ != expected['torch']:
            broken('torch', f'运行时版本不匹配：{torch.__version__} / {expected["torch"]}')
        elif not torch.cuda.is_available():
            hardware_error = '没有可用 CUDA 设备，请检查 NVIDIA 显卡和驱动。'
        else:
            try:
                if torch.ones(16, device='cuda').sum().item() != 16:
                    raise RuntimeError('CUDA 小运算结果异常')
            except Exception as error:
                hardware_error = str(error)
    return {'repair_prefixes': sorted(prefixes), 'module_errors': errors, 'hardware_error': hardware_error}


def main() -> int:
    root = Path(sys.argv[1]).resolve()
    if len(sys.argv) > 2 and sys.argv[2] == '--probe':
        socket.create_connection = no_network
        socket.socket.connect = no_network
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
        spec = json.loads(Path(sys.argv[3]).read_text(encoding='utf-8'))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = probe_existing(root, spec)
        Path(sys.argv[4]).write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        return 0
    runtime = root / 'outputs/offline-resources'
    ready = runtime / 'ready.json'
    ready.unlink(missing_ok=True)
    log = root / 'logs/offline-resources-verify.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w', encoding='utf-8') as stream, contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
        try:
            # Check functions are intentionally independent from the application's
            # downloader. Reject accidental network calls during future changes.
            socket.create_connection = no_network
            socket.socket.connect = no_network
            os.environ['HF_HUB_OFFLINE'] = '1'
            os.environ['TRANSFORMERS_OFFLINE'] = '1'
            manifest = json.loads((runtime / 'manifest.json').read_text(encoding='utf-8'))
            if manifest.get('schema') != 1:
                raise RuntimeError('离线清单版本不受支持')
            check_files(root, manifest)
            environment = check_environment(root, manifest)
            temporary = ready.with_suffix('.new')
            temporary.write_text(json.dumps({'ready': True, 'checked_at': time.time(),
                'application_version': manifest['application_version'], 'profile': manifest['profile'],
                'environment': environment}, ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(ready)
            print('离线补齐完成。请重新打开工作台。', flush=True)
            return 0
        except Exception:
            traceback.print_exc()
            return 1


if __name__ == '__main__':
    raise SystemExit(main())
