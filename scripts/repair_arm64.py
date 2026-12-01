"""创14 N1X 离线修复事务。由安装器使用现有工作台 Python 执行。"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
import zipfile
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    from app.arm64_runtime import backend_environment, confined, digest, is_windows_arm64, pe_machine, launch_args
    from app.process_lock import InterProcessLock
except ModuleNotFoundError as error:
    if error.name not in {'app', 'app.arm64_runtime', 'app.process_lock'}:
        raise
    # 安装器的首次检查在临时目录执行，目标旧版本尚无 ARM64 模块。
    from arm64_runtime import backend_environment, confined, digest, is_windows_arm64, pe_machine, launch_args
    from process_lock import InterProcessLock


class H3GenerationError(RuntimeError):
    pass


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.arm64-writing')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def validate_root(root):
    root = Path(os.path.abspath(root))
    if root == Path(root.anchor) or not (root / 'app/server.py').is_file():
        raise ValueError('请选择已有 MiniMax H3 工作台安装目录')
    for path in [root, *root.parents]:
        if (path / '.git').exists():
            raise ValueError('修复器不能覆盖开发源码仓库')
    for relative in ('config', 'outputs/runtime', 'vendor/ComfyUI', 'app', 'scripts', 'runtime/python', 'runtime/service-python'):
        path = root / relative
        while path != root.parent:
            if path.exists() and getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
                raise ValueError('修复路径包含目录连接或重解析点：' + str(path))
            path = path.parent
    if not any((root / name).is_file() for name in ('runtime/service-python/python.exe','runtime/python/python.exe')):
        raise ValueError('服务Python缺失，请重新运行更新包的独立Python自动修复入口')
    return root.resolve()


def preflight(root, *, maintenance=False):
    validate_root(root)
    version_file = root / 'web/studio/version.json'
    if version_file.is_file():
        version = json.loads(version_file.read_text(encoding='utf-8-sig'))['version']
        manifest_file = root / 'scripts/h3-arm64-dependencies.json'
        manifest = json.loads(manifest_file.read_text(encoding='utf-8')) if manifest_file.is_file() else {}
        maximum = manifest.get('application_version') or (None if manifest.get('feature') == 'h3-arm64' else '0.4.182')
        if maximum and tuple(map(int, version.split('.'))) > tuple(map(int, maximum.split('.'))):
            raise RuntimeError('目标工作台高于本修复清单版本，已拒绝降级；需要使用匹配的累计更新包')
    if not is_windows_arm64():
        raise RuntimeError('此修复包仅适用于 Windows ARM64 NVIDIA 创14/N1X，不适用于 x64 或骁龙')
    import psutil
    own = {os.getpid(), os.getppid()}
    for process in psutil.process_iter(['pid', 'name', 'exe', 'cmdline']):
        if process.pid in own:
            continue
        try:
            info = process.info
            name = (info['name'] or '').lower()
            arguments = (info['cmdline'] or []) + [info['exe'] or '']
            belongs = any(root.as_posix().lower() in str(value).replace('\\', '/').lower() for value in arguments)
            if name.startswith('minimax-h3-workbench') and not (maintenance and belongs):
                raise RuntimeError('请先退出工作台，再运行修复包')
            if belongs and name in {'python.exe', 'pythonw.exe'}:
                raise RuntimeError('安装目录仍有后台服务或生成任务，请先正常停止：PID ' + str(process.pid))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    try:
        result = subprocess.run(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader'],
                                capture_output=True, text=True, timeout=20, check=True,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.stdout.strip():
            return {'gpu_driver': result.stdout.strip()}
    except (OSError, subprocess.SubprocessError):
        pass
    # 某些 OEM ARM64 驱动未把 nvidia-smi 加入 PATH；原生 CUDA 运算仍由后续真实检查决定。
    command = "$ErrorActionPreference='Stop'; @(Get-CimInstance Win32_VideoController | Where-Object { $_.Name -match 'NVIDIA' -or $_.PNPDeviceID -match 'VEN_10DE' } | Select-Object Name,DriverVersion) | ConvertTo-Json -Compress"
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, text=True, timeout=30, check=True,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if not result.stdout.strip() or not json.loads(result.stdout):
        raise RuntimeError('没有检测到 NVIDIA GPU，请先安装华硕对应的 ARM64 NVIDIA 驱动')
    return {'gpu_driver': json.loads(result.stdout)}


def verify(file, spec):
    if not file.is_file() or file.stat().st_size != spec['size'] or digest(file) != spec['sha256']:
        raise ValueError('修复资源缺失、未下载完成或 SHA256 不匹配：' + str(file))


def safe_unzip(archive, destination):
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            target = confined(destination, entry.filename.replace('\\', '/'))
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('不接受归档符号链接')
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.open(entry) as src, target.open('wb') as dst:
                    shutil.copyfileobj(src, dst)


def verify_environment(directory, manifest):
    python = directory / 'standalone-env/python.exe'
    if pe_machine(python) != 0xaa64:
        raise ValueError('解包后的 Python 不是原生 ARM64')
    for name, spec in manifest['runtime_files'].items():
        verify(confined(directory, name), spec)
    return python


def reusable_environment(runtime_root, manifest):
    version = manifest['version']
    candidates = [runtime_root / version, *sorted(runtime_root.glob(version + '.preparing-*'), reverse=True)]
    for candidate in candidates:
        try:
            candidate = confined(runtime_root, candidate.name)
            return candidate, verify_environment(candidate, manifest), candidate.name != version
        except (OSError, ValueError):
            continue
    raise ValueError('没有完整可复用的 ARM64 环境')


CUDA_PROBE = r'''
import json, platform, torch, torch.nn.functional as F
import comfy_kitchen.backends.cuda._C, comfy_aimdo.control, cv2, av, safetensors, transformers
import importlib.metadata as metadata
assert metadata.version('comfy-kitchen') == '0.2.40'
assert metadata.version('comfy-aimdo') == '0.6.0'
assert platform.machine().lower() in ('arm64', 'aarch64'), 'Python is not native ARM64'
assert torch.version.cuda and torch.cuda.is_available(), 'Native CUDA is unavailable; update ASUS NVIDIA ARM64 driver'
x = torch.arange(16, device='cuda', dtype=torch.float32).reshape(4,4)
assert torch.allclose((x @ x).cpu(), x.cpu() @ x.cpu())
q = torch.randn(1,2,16,64,device='cuda',dtype=torch.float16)
assert torch.isfinite(F.scaled_dot_product_attention(q,q,q)).all().item()
torch.cuda.synchronize()
print(json.dumps({'architecture':platform.machine(),'torch':torch.__version__,'cuda':torch.version.cuda,
 'gpu':torch.cuda.get_device_name(0),'capability':torch.cuda.get_device_capability(0),
 'gpu_memory_bytes':torch.cuda.get_device_properties(0).total_memory,'cuda_tensor':True,'sdpa':True}))
'''


def smoke_prompt(root, *, all_models=False):
    from app.h3_workflow import H3Request, build_prompt
    from app.external_models import apply_models, load_settings
    from app.h3_models import prepare_models
    if all_models:
        from app.h3_models import load_manifest
        catalog = load_manifest(root)
        graph = {}
        for index, name in enumerate(catalog['models']):
            directory, filename = name.split('/', 1)
            loader, field = {'diffusion_models': ('UNETLoader', 'unet_name'), 'text_encoders': ('CLIPLoader', 'clip_name'),
                             'vae': ('VAELoader', 'vae_name'), 'loras': ('LoraLoaderModelOnly', 'lora_name')}[directory]
            graph[str(index)] = {'class_type': loader, 'inputs': {field: filename}}
        prepare_models(root, root / 'vendor/ComfyUI', graph, lambda percent, message: print(f'[{percent}%] {message}', flush=True))
    request = H3Request(mode='keyframes', prompt='[Shot 1] A red ball rests on a plain wooden table. Fixed camera, soft daylight.\noverall_soundscape: quiet room.\nnon_diegetic_music: none.',
                        resolution='0.2MP 16:9 - 608x352', duration=2, steps=4, seed=20261120)
    prompt = build_prompt(request, acceleration_mode='standard', nsfw_enabled=False)
    settings = {**load_settings(root)['h3'], 'loras': []}
    apply_models(prompt, 'h3', root, settings=settings)
    prompt['9']['inputs']['steps'] = 4
    prompt['92']['inputs']['filename_prefix'] = 'arm64-repair/smoke-' + uuid.uuid4().hex[:8]
    print('准备 H3 真实生成验收：608×352、约2秒、4步；已有模型复用，缺失的基础权重按固定魔塔清单下载。', flush=True)
    prepare_models(root, root / 'vendor/ComfyUI', prompt, lambda percent, message: print(f'[{percent}%] {message}', flush=True))
    return prompt


def smoke_video(root, opener, port, prompt, log_dir):
    body = json.dumps({'prompt': prompt, 'client_id': 'arm64-repair-' + uuid.uuid4().hex}).encode('utf-8')
    request = urllib.request.Request(f'http://127.0.0.1:{port}/prompt', data=body, headers={'Content-Type': 'application/json'})
    try:
        with opener.open(request, timeout=30) as response:
            submission = json.load(response)
    except urllib.error.HTTPError as error:
        (log_dir / 'prompt-error.json').write_bytes(error.read())
        raise RuntimeError('H3 生成验收提交失败，请查看 prompt-error.json') from error
    prompt_id = submission.get('prompt_id')
    if not prompt_id or submission.get('node_errors'):
        raise RuntimeError('H3 生成验收未被后端接受：' + json.dumps(submission, ensure_ascii=False))
    atomic_json(log_dir / 'smoke-prompt.json', {'prompt_id': prompt_id, 'prompt': prompt})
    print('正在实际生成 H3 验收短片，完成并解码通过后才激活修复。', flush=True)
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        with opener.open(f'http://127.0.0.1:{port}/history/{prompt_id}', timeout=15) as response:
            history = json.load(response).get(prompt_id)
        if history:
            status = history.get('status', {})
            if status.get('status_str') == 'error':
                atomic_json(log_dir / 'smoke-history.json', history)
                raise RuntimeError('H3 实际生成失败，请查看 smoke-history.json 和 comfy-probe.log')
            if status.get('completed'):
                atomic_json(log_dir / 'smoke-history.json', history)
                for output in history.get('outputs', {}).values():
                    for kind in ('videos', 'images', 'gifs'):
                        for asset in output.get(kind, []):
                            if asset.get('type') != 'output' or not asset.get('filename', '').lower().endswith(('.mp4', '.webm', '.mkv')):
                                continue
                            path = confined(root / 'outputs/comfy', asset.get('subfolder', '') + '/' + asset['filename'] if asset.get('subfolder') else asset['filename'])
                            ffmpeg = root / 'runtime/ffmpeg/ffmpeg.exe'
                            result = subprocess.run([str(ffmpeg), '-v', 'error', '-i', str(path), '-f', 'null', '-'],
                                                    capture_output=True, timeout=90, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                            if result.returncode or not path.is_file() or path.stat().st_size == 0:
                                raise RuntimeError('H3 已返回文件，但视频完整解码失败')
                            return {'video_generation_verified': True, 'video_path': str(path.relative_to(root)),
                                    'video_sha256': digest(path), 'prompt_id': prompt_id, 'full_decode': True}
                raise RuntimeError('H3 生成结束但没有返回可验证的视频')
        time.sleep(2)
    raise RuntimeError('H3 实际生成超过30分钟，未激活新环境；请查看生成日志与内存占用')


def probe(python, root, log_dir, *, all_models=False):
    env = backend_environment(os.environ)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    result = subprocess.run([str(python), '-I', '-c', CUDA_PROBE], capture_output=True, text=True,
                            encoding='utf-8', errors='replace', env=env, timeout=180, creationflags=flags)
    (log_dir / 'cuda-probe.log').write_text(result.stdout + result.stderr, encoding='utf-8')
    if result.returncode:
        raise RuntimeError('ARM64 CUDA 运算或原生依赖检查失败，请查看 cuda-probe.log；没有激活新环境')
    report = json.loads(result.stdout.strip().splitlines()[-1])
    prompt = smoke_prompt(root, all_models=all_models)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    comfy = root / 'vendor/ComfyUI'
    command = [str(python), '-u', str(comfy / 'main.py'), '--listen', '127.0.0.1', '--port', str(port),
               '--normalvram', '--disable-auto-launch', '--output-directory', str(root / 'outputs/comfy'), *launch_args()]
    env['MINIMAX_PROJECT_ROOT'] = str(root)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    required = {'MiniMaxH3ImageToVideo', 'MiniMaxH3ReferenceToVideo', 'MiniMaxUnboundedBasicScheduler',
                'UNETLoader', 'CLIPLoader', 'VAELoader', 'VAEDecodeAudio', 'CreateVideo', 'SaveVideo'}
    with (log_dir / 'comfy-probe.log').open('w', encoding='utf-8') as log:
        process = subprocess.Popen(command, cwd=comfy, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        try:
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError('ARM64 H3 后端提前退出，请查看 comfy-probe.log')
                try:
                    with opener.open(f'http://127.0.0.1:{port}/object_info', timeout=3) as response:
                        nodes = json.load(response)
                except (OSError, TimeoutError):
                    time.sleep(1)
                    continue
                missing = required - nodes.keys()
                if missing:
                    raise RuntimeError('ARM64 后端缺少 H3 节点：' + ', '.join(sorted(missing)))
                report['h3_nodes'] = sorted(required)
                try:
                    report.update(smoke_video(root, opener, port, prompt, log_dir))
                except Exception as error:
                    raise H3GenerationError(str(error)) from error
                return report
            raise RuntimeError('ARM64 H3 后端启动超时，请查看 comfy-probe.log')
        finally:
            if process.poll() is None:
                process.terminate()  # 仅结束本修复器刚创建的检查进程。
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


def repair_corrupt_models(root, emit):
    from app.h3_models import load_manifest
    from app.clone_depth_runtime import matches, download_verified
    models = (root / 'vendor/ComfyUI/models').resolve()
    changed = False
    for name, spec in load_manifest(root)['models'].items():
        target = confined(models, name)
        if matches(target, spec, verify_hash=True, emit=emit):
            continue
        if shutil.disk_usage(models).free < spec['size']:
            raise RuntimeError('空间不足，无法在保留原模型的同时修复：' + name)
        emit(0, '正在修复缺失或内容损坏的 H3 模型：' + name)
        replacement = target.with_name(target.name + '.arm64-replacement')
        download_verified(spec['urls'], replacement, spec, emit)
        if target.exists():
            target.rename(target.with_name(target.name + '.arm64-corrupt-' + uuid.uuid4().hex[:8]))
        replacement.replace(target)
        changed = True
    return changed


def repair(root, offline, extractor, *, maintenance=False, online=False, emit=lambda *_: None):
    hardware = preflight(root, maintenance=maintenance) if maintenance else preflight(root)
    manifest_path = root / 'scripts/h3-arm64-dependencies.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    runtime_root = root / 'outputs/runtime/h3-arm64'
    runtime_root.mkdir(parents=True, exist_ok=True)
    with InterProcessLock(runtime_root / 'repair.lock', timeout_seconds=1):
        for spec in manifest['resources'] + manifest['wheels'] + [manifest['support']]:
            verify(confined(offline, spec['name']), spec)
        log_dir = root / 'logs/arm64-repair' / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6])
        log_dir.mkdir(parents=True)
        target = runtime_root / manifest['version']
        try:
            target, python, staged = reusable_environment(runtime_root, manifest)
        except (OSError, ValueError):
            required_bytes = sum(spec['size'] for spec in manifest['runtime_files'].values()) + 2 * 1024**3
            if shutil.disk_usage(runtime_root).free < required_bytes:
                raise RuntimeError('磁盘空间不足，原生 ARM64 环境需要约 ' + str(round(required_bytes / 1024**3, 1)) + ' GB 可用空间')
            target = runtime_root / (manifest['version'] + '.preparing-' + uuid.uuid4().hex[:8])
            target.mkdir()
            first = sorted(manifest['resources'], key=lambda item: item['name'])[0]
            with (log_dir / 'extract.log').open('w', encoding='utf-8') as log:
                subprocess.run([str(extractor), 'x', str(offline / first['name']), '-o' + str(target),
                                'standalone-env/*', '-y', '-bsp0'], stdout=log, stderr=subprocess.STDOUT,
                               timeout=1800, check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            site = target / 'standalone-env/Lib/site-packages'
            for pattern in ('comfy_kitchen-*.dist-info', 'comfy_aimdo-*.dist-info'):
                for old in site.glob(pattern):
                    old.rename(old.with_name(old.name + '.pre-arm64-update'))
            for spec in manifest['wheels']:
                safe_unzip(offline / spec['name'], target / 'standalone-env/Lib/site-packages')
            for name in manifest['excluded_files']:
                confined(target / 'standalone-env', name).unlink(missing_ok=True)
            python = verify_environment(target, manifest)
            staged = True
        support_spec = manifest['support']
        comfy = root / 'vendor/ComfyUI'
        backups = log_dir / 'backend-before'
        changed = []
        marker = root / 'config/h3-arm64-active.json'
        settings_path = root / 'config/control-panel-settings.json'
        originals = {path.relative_to(root).as_posix(): path.read_bytes() if path.exists() else None
                     for path in (marker, settings_path)}
        for name, data in originals.items():
            if data is not None:
                saved = log_dir / 'config-before' / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(data)
        try:
            with zipfile.ZipFile(offline / support_spec['name']) as source:
                for name, expected in support_spec['files'].items():
                    data = source.read(name)
                    import hashlib
                    if hashlib.sha256(data).hexdigest() != expected:
                        raise ValueError('支持包文件不匹配：' + name)
                    destination = confined(comfy, name)
                    if destination.is_file() and digest(destination) == expected:
                        continue
                    if destination.exists():
                        backup = confined(backups, name)
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(destination, backup)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    changed.append(name)
                    destination.write_bytes(data)
            atomic_json(log_dir / 'transaction.json', {'changed': changed,
                        'original_configs': {name: data is not None for name, data in originals.items()}})
            emit(0, '正在执行原生 CUDA、完整 H3 基础模型、实际视频生成及解码验收')
            try:
                report = {**hardware, **(probe(python, root, log_dir, all_models=True) if online else probe(python, root, log_dir))}
            except H3GenerationError:
                # 普通复用按大小检查；真实生成失败才完整扫描权重，避免同大小坏文件永久复用。
                if not online or not repair_corrupt_models(root, emit):
                    raise
                report = {**hardware, **probe(python, root, log_dir, all_models=True)}
            if not all(report.get(name) is True for name in ('cuda_tensor', 'sdpa', 'video_generation_verified', 'full_decode')):
                raise RuntimeError('CUDA 或实际视频生成验收未完整通过，拒绝激活新环境')
            if staged:
                final = runtime_root / manifest['version']
                if final.exists():
                    final.rename(runtime_root / (manifest['version'] + '.previous-' + uuid.uuid4().hex[:8]))
                target.rename(final)
                target = final
            shutil.copy2(offline / support_spec['name'], target / support_spec['name'])
            settings = json.loads(originals['config/control-panel-settings.json'].decode('utf-8-sig')) if originals['config/control-panel-settings.json'] else {}
            old_mode = settings.get('acceleration_mode', 'standard')
            settings.update(acceleration_mode='turbo_8step' if old_mode.startswith('turbo') else 'standard', sage_attention_enabled=False)
            atomic_json(settings_path, settings)
            state = {'schema': 1, 'version': manifest['version'], 'manifest_sha256': digest(manifest_path),
                     'log_directory': str(log_dir.relative_to(root)), 'validation': report}
            atomic_json(marker, state)  # CUDA、节点及全文件校验均成功后才激活。
            atomic_json(log_dir / 'result.json', {'success': True, **state})
            print('ARM64 CUDA、H3 节点、实际视频生成和完整解码检查通过，工作台已使用原生推理环境。')
        except BaseException as error:
            for name in reversed(changed):
                destination, backup = confined(comfy, name), confined(backups, name)
                if backup.exists():
                    shutil.copy2(backup, destination)
                else:
                    destination.unlink(missing_ok=True)
            for name, data in originals.items():
                destination = root / name
                if data is None:
                    destination.unlink(missing_ok=True)
                else:
                    destination.write_bytes(data)
            atomic_json(log_dir / 'result.json', {'success': False, 'error': str(error), 'activated': False})
            raise


def rollback(root):
    preflight(root)
    marker = root / 'config/h3-arm64-active.json'
    state = json.loads(marker.read_text(encoding='utf-8'))
    log_dir = confined(root, state['log_directory'])
    if not log_dir.is_relative_to((root / 'logs/arm64-repair').resolve()):
        raise ValueError('恢复记录路径不合法')
    transaction = json.loads((log_dir / 'transaction.json').read_text(encoding='utf-8'))
    with InterProcessLock(root / 'outputs/runtime/h3-arm64/repair.lock', timeout_seconds=1):
        for name in reversed(transaction['changed']):
            destination = confined(root / 'vendor/ComfyUI', name)
            backup = confined(log_dir / 'backend-before', name)
            if backup.exists():
                shutil.copy2(backup, destination)
            else:
                destination.unlink(missing_ok=True)
        for name, existed in transaction['original_configs'].items():
            if name not in {'config/h3-arm64-active.json', 'config/control-panel-settings.json'}:
                raise ValueError('恢复记录包含未知配置')
            destination = root / name
            if name == 'config/control-panel-settings.json':
                previous = json.loads((log_dir / 'config-before' / name).read_text(encoding='utf-8-sig')) if existed else {}
                current = json.loads(destination.read_text(encoding='utf-8-sig')) if destination.exists() else {}
                for key in ('acceleration_mode', 'sage_attention_enabled'):
                    if key in previous:
                        current[key] = previous[key]
                    else:
                        current.pop(key, None)
                atomic_json(destination, current)
                continue
            if existed:
                shutil.copy2(log_dir / 'config-before' / name, destination)
            else:
                destination.unlink(missing_ok=True)
        atomic_json(log_dir / 'rollback.json', {'success': True, 'time': time.strftime('%Y-%m-%d %H:%M:%S')})
    print('已恢复修复前的后端文件和设置，ARM64 环境文件保留供后续排查。')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--offline', type=Path)
    parser.add_argument('--extractor', type=Path)
    parser.add_argument('--preflight', action='store_true')
    parser.add_argument('--rollback', action='store_true')
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--auto', action='store_true', help='自动识别 ARM64，从魔塔补齐并生成验收；其他架构不执行')
    args = parser.parse_args()
    if args.auto:
        if not is_windows_arm64():
            print('当前为非 ARM64 系统，继续使用既有运行环境。')
            return
        from app.arm64_dependencies import ensure
        ensure(args.root, lambda percent, message: print(f'[{percent}%] {message}', flush=True))
        return
    root = validate_root(args.root)
    if args.rollback:
        rollback(root)
    elif args.preflight:
        print(json.dumps(preflight(root), ensure_ascii=False))
        if args.manifest and args.offline:
            manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
            for spec in manifest['resources'] + manifest['wheels'] + [manifest['support']]:
                verify(confined(args.offline.resolve(), spec['name']), spec)
    else:
        if not args.offline or not args.extractor:
            parser.error('修复需要 --offline 和 --extractor')
        repair(root, args.offline.resolve(), args.extractor.resolve())


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('修复失败：' + str(error), file=sys.stderr, flush=True)
        raise SystemExit(1)
