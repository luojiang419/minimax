"""本机扩展工作流环境：引用已安装的节点与 Python 补充包，独立后端共用 GPU 调度。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import socket
import subprocess
import sys
import time
from pathlib import Path

from .comfy_client import ComfyClient, ComfyError
from .external_models import ROOT, atomic_json
from .process_lock import InterProcessLock


def profile(root=ROOT, *, verify_integrity=True):
    root = Path(root)
    path = Path(root) / 'config/workflow-extensions.json'
    if path.is_file():
        try:
            data = validate_profile(json.loads(path.read_text(encoding='utf-8')))
            # 核心升级后旧登记路径不能继续覆盖新版 Python 依赖。
            from .h3_dependencies import backend_python_path, load_manifest
            compatibility = backend_python_path(root, load_manifest(root)) if (root/'scripts/h3-dependencies.json').is_file() else None
            if compatibility:
                data['compatibility'] = str(compatibility)
            return data
        except (ValueError, OSError):
            pass
    from .workflow_dependencies import destination, load_manifest, valid_tree
    manifest = load_manifest(root)
    directory = destination(root, manifest)
    # 设置页只探测安装入口；启动或补齐后端仍按清单验证完整内容。
    installed = valid_tree(directory, manifest) if verify_integrity else (
        directory / 'python_packages/diffusers/__init__.py').is_file()
    if not installed:
        raise ValueError('缺少本机扩展工作流环境，请点击补齐资源自动安装')
    python = next((p for p in (root / 'runtime/python/python.exe', root / '.venv/Scripts/python.exe', root / '.venv/bin/python') if p.is_file()), Path(sys.executable))
    data = {'schema': 1, 'port': 18191, 'python': str(python), 'project_root': str(root.resolve()),
            'custom_nodes': str(directory / 'custom_nodes'), 'python_packages': str(directory / 'python_packages'),
            'models': str(root / 'vendor/ComfyUI/models'), 'dependency_version': manifest['version'],
            'compatibility': str(root / 'outputs/runtime/h3-python' / manifest['base_dependency_version'])}
    return validate_profile(data)


def validate_profile(data):
    if data.get('schema') != 1 or not 1024 <= int(data.get('port', 0)) <= 65535:
        raise ValueError('扩展环境配置无效')
    for key in ('python', 'project_root', 'custom_nodes', 'python_packages', 'models', 'compatibility'):
        if not Path(data.get(key, '')).is_absolute() or (key != 'compatibility' and not Path(data[key]).exists()):
            raise ValueError('扩展环境路径不存在：' + key)
    for name in ('rgthree-comfy/__init__.py', 'ComfyUI_UltimateSDUpscale/__init__.py', 'ComfyUI-Florence2/__init__.py'):
        if not (Path(data['custom_nodes']) / name).is_file():
            raise ValueError('扩展节点文件已丢失：' + name)
    return data


def register(root, directory):
    root = Path(root).resolve(); directory = Path(directory).expanduser().resolve()
    from .config import COMFY_DIR
    from .h3_dependencies import load_manifest
    previous = root / 'config/workflow-extensions.json'
    old = json.loads(previous.read_text(encoding='utf-8')) if previous.is_file() else {}
    python = next((p for p in (root / 'runtime/python/python.exe', root / '.venv/Scripts/python.exe', root / '.venv/bin/python') if p.is_file()), Path(sys.executable))
    data = {'schema': 1, 'port': old.get('port', 18191), 'python': str(python), 'project_root': str(root),
            'custom_nodes': str(directory / 'custom_nodes'), 'python_packages': str(directory / 'python_packages'),
            'models': str(COMFY_DIR / 'models'),
            'compatibility': str(root / 'outputs/runtime/h3-python' / load_manifest(root)['version'])}
    validate_profile(data)
    atomic_json(previous, data)
    return data


def available(root=ROOT):
    try:
        profile(root)
        return True
    except (OSError, ValueError, TypeError):
        return False


class RecipeClient(ComfyClient):
    def __init__(self, root=ROOT):
        super().__init__()
        self.recipe_root = Path(root)
        self.settings = profile(root)
        self.base_url = f'http://127.0.0.1:{int(self.settings["port"])}'

    def ensure_running(self):
        import psutil
        from .h3_dependencies import prepare_h3_dependencies
        from .comfy_client import _install_external_models
        production = Path(self.settings['project_root'])
        signature = hashlib.sha256(Path(__file__).read_bytes() +
            (production / 'comfy_extensions/minimax_external_models/__init__.py').read_bytes() +
            json.dumps(self.settings, sort_keys=True).encode()).hexdigest()
        directory = self.recipe_root / 'outputs/runtime/workflow-backend'
        directory.mkdir(parents=True, exist_ok=True)
        with InterProcessLock(directory / 'startup.lock', 180):
            record = directory / 'process.json'
            saved = json.loads(record.read_text(encoding='utf-8')) if record.is_file() else {}
            owned = False
            try:
                process = psutil.Process(saved.get('pid', 0))
                owned = process.create_time() == saved.get('created') and 'app.workflow_runtime' in process.cmdline()
            except (psutil.Error, ValueError):
                pass
            running = False
            try:
                self._get_json('/system_stats', timeout=2)
                running = True
            except (OSError, ValueError):
                pass
            if running:
                if not owned:
                    raise ComfyError('扩展端口由其他后端占用，未接管')
                try:
                    listeners = psutil.net_connections(kind='tcp')
                except psutil.Error as error:
                    raise ComfyError('无法确认扩展端口归属，未接管') from error
                if not any(row.pid == process.pid and row.status == psutil.CONN_LISTEN and row.laddr.port == int(self.settings['port']) for row in listeners):
                    raise ComfyError('扩展端口归属与登记进程不一致，未接管')
                if saved.get('signature') == signature:
                    return
                queue = self._get_json('/queue')
                if queue.get('queue_running') or queue.get('queue_pending'):
                    raise ComfyError('扩展环境已更新，等待现有任务结束后再切换')
                process.terminate(); process.wait(timeout=15); owned = False
            if owned:
                raise ComfyError('扩展后端仍在启动或没有响应，请检查扩展后端日志')
            with socket.socket() as probe:
                try:
                    probe.bind(('127.0.0.1', int(self.settings['port'])))
                except OSError as error:
                    raise ComfyError('扩展端口被占用，未结束其他程序') from error
            # 核心运行时仍按完整依赖清单检查，扩展节点来自已登记的本机环境。
            prepare_h3_dependencies(production, production / 'vendor/ComfyUI')
            _install_external_models()
            env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONNOUSERSITE': '1'}
            for key in ('PYTHONHOME', 'PYTHONPATH'):
                env.pop(key, None)
            with (directory / 'backend.log').open('ab') as log:
                options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
                child = subprocess.Popen([self.settings['python'], '-s', '-X', 'utf8', '-u', '-m', 'app.workflow_runtime',
                    '--serve', '--root', str(self.recipe_root)], cwd=production, env=env, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=log, **options)
            atomic_json(record, {'pid': child.pid, 'created': psutil.Process(child.pid).create_time(), 'port': self.settings['port'], 'signature': signature})
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise ComfyError('扩展后端启动失败，请查看 outputs/runtime/workflow-backend/backend.log')
                try:
                    self._get_json('/system_stats', timeout=2)
                    return
                except (OSError, ValueError):
                    time.sleep(.3)
            raise ComfyError('扩展后端启动超时，请查看后端日志')

    def prepare_image_backend(self, emit=lambda *_: None):
        emit(0, '正在准备多阶段工作流扩展环境')
        self.ensure_running()
        emit(100, '扩展环境已就绪')

    def prepare_external_backend(self):
        if 'MiniMaxExternalModels' not in self._get_json('/object_info'):
            raise ComfyError('扩展环境缺少模型路径桥，请重新启动扩展后端')

    def cancel_prompt(self, prompt_id):
        return super().cancel_prompt(prompt_id)


def serve(root):
    settings = profile(root)
    base = Path(root) / 'outputs/runtime/workflow-backend'
    for name in ('input', 'output', 'temp', 'user', 'custom_nodes'):
        (base / name).mkdir(parents=True, exist_ok=True)
    production = Path(settings['project_root']); comfy = production / 'vendor/ComfyUI'
    import yaml
    paths = {'workbench_extensions': {'custom_nodes': settings['custom_nodes']},
             'workbench_nodes': {'custom_nodes': str(comfy / 'custom_nodes')},
             'workbench_models': {'base_path': str(comfy / 'models')}}
    for category in ('diffusion_models', 'text_encoders', 'vae', 'loras', 'upscale_models'):
        paths['workbench_models'][category] = category
    config = base / 'extra_model_paths.yaml'
    config.write_text(yaml.safe_dump(paths), encoding='utf-8')
    os.environ.update(PYTHONNOUSERSITE='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MINIMAX_PROJECT_ROOT=str(root))
    os.environ['PATH'] = str(production / 'runtime/ffmpeg') + os.pathsep + os.environ.get('PATH', '')
    sys.path[:0] = [settings['python_packages'], settings['compatibility'], str(comfy)]
    os.chdir(comfy)
    sys.argv = [str(comfy / 'main.py'), '--listen', '127.0.0.1', '--port', str(settings['port']),
                '--base-directory', str(base), '--models-directory', settings['models'], '--extra-model-paths-config', str(config),
                '--lowvram', '--reserve-vram', '2', '--vram-headroom', '2', '--disable-auto-launch', '--database-url', 'sqlite:///:memory:']
    # 工作台与 ComfyUI 都有 app 包；进入独立后端前清理启动器的包命名空间。
    for name in list(sys.modules):
        if name == 'app' or name.startswith('app.'):
            del sys.modules[name]
    runpy.run_path(str(comfy / 'main.py'), run_name='__main__')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--serve', action='store_true'); parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    if args.serve:
        serve(args.root)
