"""MOSS 使用独立的版本化 ComfyUI 环境；与现有 H3 后端共用 GPU 调度锁。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from .comfy_client import ComfyClient, ComfyError
from .external_models import ROOT, atomic_json
from .process_lock import InterProcessLock


def profile(root=ROOT, *, verify_integrity=True):
    path = Path(root) / 'config/moss-runtime.json'
    if not path.is_file():
        from .moss_dependencies import default_profile
        data = default_profile(root, verify_integrity=verify_integrity)
    else:
        data = json.loads(path.read_text(encoding='utf-8'))
        if (Path(root)/'scripts/moss-dependencies.json').is_file():
            from .moss_dependencies import load, default_profile
            if data.get('version') != load(root)['version']:
                previous = data
                data = default_profile(root, verify_integrity=verify_integrity)
                data.update({key: previous[key] for key in ('port', 'models', 'python') if key in previous})
                if verify_integrity:
                    atomic_json(path, data)
    if data.get('schema') != 1 or not 1024 <= data.get('port', 0) <= 65535:
        raise ValueError('MOSS 环境配置无效')
    for key in ('python', 'backend', 'python_packages', 'models'):
        if not Path(data[key]).is_absolute() or not Path(data[key]).exists():
            raise ValueError('MOSS 环境组件缺失：' + key)
    if not (Path(data['backend']) / 'comfy/text_encoders/moss_image.py').is_file():
        raise ValueError('MOSS 环境缺少原生编码器支持')
    if verify_integrity and not path.is_file():
        atomic_json(path, data)
    return data


def available(root=ROOT, *, verify_integrity=True):
    try:
        profile(root, verify_integrity=verify_integrity)
        return True
    except (ValueError, OSError, KeyError, TypeError):
        return False


class MossClient(ComfyClient):
    def __init__(self, root=ROOT):
        super().__init__()
        self.moss_root = Path(root)
        self.settings = profile(root)
        self.base_url = f"http://127.0.0.1:{self.settings['port']}"

    def ensure_running(self):
        import psutil
        base = self.moss_root / 'outputs/runtime/moss-backend'
        base.mkdir(parents=True, exist_ok=True)
        compatibility = b''
        for folder in self.settings.get('extra_python_paths', []):
            marker = Path(folder)/'ready.json'
            compatibility += marker.read_bytes() if marker.is_file() else b'missing-compatibility'
        signature = hashlib.sha256(Path(__file__).read_bytes() + json.dumps(self.settings, sort_keys=True).encode() + compatibility).hexdigest()
        with InterProcessLock(base / 'startup.lock', 180):
            record = base / 'process.json'
            saved = json.loads(record.read_text(encoding='utf-8')) if record.is_file() else {}
            process = None
            try:
                candidate = psutil.Process(saved.get('pid', 0))
                command = candidate.cmdline()
                same_root = '--root' in command and Path(command[command.index('--root')+1]).resolve() == self.moss_root.resolve()
                if candidate.create_time() == saved.get('created') and 'app.moss_runtime' in command and same_root:
                    process = candidate
            except (psutil.Error, ValueError, IndexError, OSError):
                pass
            running = False
            try:
                self._get_json('/system_stats', timeout=2)
                running = True
            except (OSError, ValueError):
                pass
            if running:
                if not process or not any(c.pid == process.pid and c.status == psutil.CONN_LISTEN and c.laddr.port == self.settings['port'] for c in psutil.net_connections(kind='tcp')):
                    raise ComfyError('MOSS 端口由其他服务占用，未接管')
                if saved.get('signature') == signature:
                    return
                queue = self._get_json('/queue')
                if queue.get('queue_running') or queue.get('queue_pending'):
                    raise ComfyError('MOSS 环境已更新，请等待现有任务结束')
                process.terminate(); process.wait(15)
            with socket.socket() as probe:
                try:
                    probe.bind(('127.0.0.1', self.settings['port']))
                except OSError as error:
                    raise ComfyError('MOSS 端口已被占用') from error
            env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONNOUSERSITE': '1'}
            for key in ('PYTHONPATH', 'PYTHONHOME'):
                env.pop(key, None)
            with (base / 'backend.log').open('ab') as log:
                child = subprocess.Popen([self.settings['python'], '-s', '-X', 'utf8', '-u', '-m', 'app.moss_runtime',
                        '--serve', '--root', str(self.moss_root)], cwd=self.moss_root, env=env,
                        stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                        **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}))
            atomic_json(record, {'pid': child.pid, 'created': psutil.Process(child.pid).create_time(), 'signature': signature})
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise ComfyError('MOSS 后端启动失败，请查看 outputs/runtime/moss-backend/backend.log')
                try:
                    self._get_json('/system_stats', timeout=2)
                    return
                except (OSError, ValueError):
                    time.sleep(.3)
            raise ComfyError('MOSS 后端启动超时')

    def prepare_image_backend(self, emit=lambda *_: None):
        emit(0, '正在启动 MOSS 独立兼容环境')
        self.ensure_running()
        emit(100, 'MOSS 环境已就绪')

    def prepare_runtime(self, emit=lambda *_: None):
        from .moss_dependencies import load, destination, prepare
        manifest = load(self.moss_root)
        if Path(self.settings['backend']).resolve().is_relative_to(destination(self.moss_root, manifest).resolve()):
            prepare(self.moss_root, emit)

    def prepare_external_backend(self):
        if 'MiniMaxExternalModels' not in self._get_json('/object_info'):
            raise ComfyError('MOSS 环境缺少工作台模型路径桥')

    def release_models_for_switch(self):
        # 启动失败时，不能把占用同一端口的其他实例当作清理目标。
        import psutil
        try:
            saved = json.loads((self.moss_root/'outputs/runtime/moss-backend/process.json').read_text(encoding='utf-8'))
            process = psutil.Process(saved['pid'])
            command = process.cmdline()
            owned = (process.create_time() == saved['created'] and 'app.moss_runtime' in command
                     and '--root' in command and Path(command[command.index('--root')+1]).resolve() == self.moss_root.resolve()
                     and any(row.pid == process.pid and row.status == psutil.CONN_LISTEN and row.laddr.port == self.settings['port']
                             for row in psutil.net_connections(kind='tcp')))
        except (psutil.Error, OSError, ValueError, KeyError, IndexError):
            owned = False
        if not owned:
            raise ComfyError('无法确认 MOSS 后端归属，未清理其他服务')
        return super().release_models_for_switch()


def serve(root):
    root = Path(root)
    settings = profile(root)
    base = root / 'outputs/runtime/moss-backend'
    for name in ('input', 'output', 'temp', 'user', 'custom_nodes'):
        (base / name).mkdir(parents=True, exist_ok=True)
    bridge = base / 'custom_nodes/minimax_external_models'
    bridge.mkdir(exist_ok=True)
    shutil.copy2(root / 'comfy_extensions/minimax_external_models/__init__.py', bridge / '__init__.py')
    diagnostics = base / 'custom_nodes/h3_generation_diagnostics'
    diagnostics.mkdir(exist_ok=True)
    shutil.copy2(root / 'comfy_extensions/h3_generation_diagnostics/__init__.py', diagnostics / '__init__.py')
    for source in settings.get('custom_nodes', []):
        source = Path(source)
        shutil.copytree(source, base / 'custom_nodes' / source.name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '.git', '*.pyc', 'node_modules', '*.safetensors', '*.pth', '*.pt', '*.ckpt', '*.gguf', 'ckpts'))
    os.environ.update(PYTHONNOUSERSITE='1', MINIMAX_PROJECT_ROOT=str(root), HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    os.environ['PATH'] = str(root / 'runtime/ffmpeg') + os.pathsep + os.environ.get('PATH', '')
    backend = Path(settings['backend'])
    sys.path[:0] = [settings['python_packages'], *settings.get('extra_python_paths', []), str(backend)]
    os.chdir(backend)
    sys.argv = [str(backend / 'main.py'), '--listen', '127.0.0.1', '--port', str(settings['port']),
                '--base-directory', str(base), '--models-directory', settings['models'], '--lowvram', '--reserve-vram', '2',
                '--disable-auto-launch', '--database-url', 'sqlite:///:memory:']
    for name in list(sys.modules):
        if name == 'app' or name.startswith('app.'):
            del sys.modules[name]
    runpy.run_path(str(backend / 'main.py'), run_name='__main__')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    if args.serve:
        serve(args.root)
