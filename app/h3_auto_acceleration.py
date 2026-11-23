"""升级时按执行主机显存迁移默认方案；专用VSA资产只清理一次。"""
from __future__ import annotations

import json
import hashlib
import logging
import os
import time
from pathlib import Path

from .external_models import atomic_json
from .h3_memory import gpu_memory_total_gb
from .process_lock import InterProcessLock

POLICY_VERSION = 2
REFERENCE_WORKFLOW = 'h3-ref-turbo4-flow'


def read(path, default=None):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else (default or {})
    except (OSError, ValueError):
        return default or {}


def recommendation(vram_gb):
    if vram_gb is None or vram_gb <= 0:
        return None
    return {'acceleration_mode': 'sage_attention' if 7.5 <= vram_gb <= 12.5 or vram_gb >= 15.5 else 'standard',
            'reference_workflow': REFERENCE_WORKFLOW if 7.5 <= vram_gb <= 12.5 else '__legacy__',
            'vram_gb': round(vram_gb, 2), 'base_steps': 12}


def ensure_policy(root: Path, *, desktop=False, vram_gb='detect') -> dict:
    """保留按显存推荐默认工作流；加速方案独立遵循设置页。"""
    root = Path(root)
    settings_path = root/'config/control-panel-settings.json'
    marker = root/'config/h3-auto-acceleration.json'
    with InterProcessLock(marker.with_suffix('.lock'), 20):
        if settings_path.exists():
            try:
                settings = json.loads(settings_path.read_text(encoding='utf-8'))
                if not isinstance(settings, dict):
                    return {'automatic': False}
            except (OSError, ValueError):
                return {'automatic': False}
        else:
            settings = {}
        state = read(marker)
        defaults = read(root/'config/workflow-center.json').get('defaults', {})
        current = settings.get('acceleration_mode')
        old_automatic = (state.get('version') == 1 and state.get('automatic') and not state.get('manual')
                         and current == state.get('applied_mode'))
        retired_vsa = not state.get('version') and current == 'vsa_4step'
        if current is None or old_automatic or retired_vsa:
            current = 'sage_attention' if old_automatic or retired_vsa or settings.get('sage_attention_enabled', True) else 'standard'
            settings.update(acceleration_mode=current, sage_attention_enabled=current in {'sage_attention', 'turbo_8step_sage'})
            if retired_vsa:
                steps = settings.get('default_steps', 12)
                if not isinstance(steps, int) or isinstance(steps, bool) or steps < 8:
                    settings['default_steps'] = 12
                state['retired_vsa_default'] = True
            atomic_json(settings_path, settings)
        remote = desktop and (settings.get('generation_engine', 'local') != 'local' or settings.get('compute_node_enabled'))
        gpu = None if remote or not (root/'vendor/ComfyUI/main.py').is_file() else gpu_memory_total_gb() if vram_gb == 'detect' else vram_gb
        plan = recommendation(gpu)
        manual_workflow = bool(state.get('manual_workflow', False))
        if state.get('version') and defaults.get('视频', '') != state.get('previous_default', ''):
            manual_workflow = True
        from .config import compatible_acceleration_mode
        effective = compatible_acceleration_mode(current)
        state.update(version=POLICY_VERSION, automatic=bool(plan and not manual_workflow and current != 'vsa_4step'),
                     manual=bool(current != 'sage_attention'), manual_workflow=manual_workflow,
                     previous_default=defaults.get('视频', ''), applied_mode=current, effective_mode=effective)
        if plan:
            state.update({key: value for key, value in plan.items() if key != 'acceleration_mode'})
        atomic_json(marker, state)
        return state


def automatic_default(root, mode, *, state=None):
    state = state if state is not None else ensure_policy(root)
    if not state.get('automatic'):
        return None
    return state.get('reference_workflow', '__legacy__') if mode == 'references' else '__legacy__'


def public_policy(state):
    return {k: state.get(k) for k in ('automatic', 'vram_gb', 'reference_workflow', 'base_steps', 'version', 'effective_mode', 'retired_vsa_default')}


def expected_native_runtime(root):
    from .h3_dependencies import load_manifest
    try:
        value = load_manifest(Path(root)).get('packages', {}).get('torch', '')
        return '+cu' in value and int(value.rsplit('+cu', 1)[1]) >= 130
    except (OSError, ValueError, KeyError):
        return False


def prepare_workflow_resources(root, pending, emit, canceled):
    from .workflow_preparation import prepare_workflow_resources as prepare
    return prepare(root, pending, emit, canceled)


def cleanup_retired_vsa(root, client=None) -> dict:
    """只处理本安装目录已知专用资产，繁忙/占用时由启动线程稍后重试。"""
    root = Path(root).resolve()
    marker = root/'config/h3-auto-acceleration.json'
    state = read(marker)
    if not state.get('applied_mode'):
        return {'cleanup_done': False, 'cleanup_reason': 'migration-not-applied'}
    if state.get('cleanup_done'):
        return state
    if (read(root/'config/control-panel-settings.json').get('acceleration_mode') == 'vsa_4step'
            or os.environ.get('MINIMAX_ACCELERATION_MODE', '').strip().lower() == 'vsa_4step'):
        # 迁移后用户主动选回VSA，不能再次删除新补齐的资产。
        state.update(cleanup_done=True, cleanup_reason='user-selected-vsa')
        atomic_json(marker, state)
        return state
    comfy = root/'vendor/ComfyUI'
    if not comfy.is_dir() or not comfy.resolve().is_relative_to(root):
        return {'cleanup_done': False, 'cleanup_reason': 'external-or-missing-runtime'}
    from .gpu_scheduler import videos_pending
    try:
        with InterProcessLock(root/'outputs/runtime/clone-gpu.lock', 0.2):
            if videos_pending(root/'outputs'):
                return {'cleanup_done': False, 'cleanup_reason': 'busy'}
            if client is not None and client._is_ready():
                queue = client._get_json('/queue', timeout=3)
                if queue.get('queue_running') or queue.get('queue_pending'):
                    return {'cleanup_done': False, 'cleanup_reason': 'busy'}
            from .h3_vsa import VSA_MODEL, _check_gates
            manifest = read(root/'scripts/h3-vsa-models.json')
            removed, remaining = [], []
            target = comfy/'models/diffusion_models'/VSA_MODEL
            if target.is_file():
                if target.stat().st_size != manifest.get('size'):
                    return {'cleanup_done': False, 'cleanup_reason': 'unexpected-model-size'}
                _check_gates(target)
                target.unlink()
                removed.append(str(target))
            for suffix in ('.part', '.download'):
                partial = target.with_name(target.name+suffix)
                if partial.is_file():
                    partial.unlink(); removed.append(str(partial))
            package = comfy/'custom_nodes/minimax_fasth3_vsa'
            if package.exists():
                if package.is_symlink() or getattr(package, 'is_junction', lambda: False)():
                    return {'cleanup_done': False, 'cleanup_reason': 'external-node-link'}
                # 不跟随链接，不删除用户在专用目录中额外保存的文件。
                known = manifest.get('nodes', {}).get('files', {})
                retired = manifest.get('retired_node_files', {})
                for relative, digest in known.items():
                    path = comfy/relative
                    if path.is_file() and path.resolve().is_relative_to(package.resolve()):
                        if hashlib.sha256(path.read_bytes()).hexdigest() in {digest, retired.get(relative)}:
                            path.unlink(); removed.append(str(path))
                        else:
                            remaining.append(str(path))
                stems = {Path(name).stem for name in known if name.endswith('.py')}
                for path in package.rglob('*.pyc'):
                    if (path.parent.name == '__pycache__' and path.stem.split('.')[0] in stems
                            and path.resolve().is_relative_to(package.resolve())):
                        path.unlink()
                for directory in sorted((p for p in package.rglob('*') if p.is_dir() and p.resolve().is_relative_to(package.resolve())), key=lambda p: len(p.parts), reverse=True):
                    try: directory.rmdir()
                    except OSError: pass
                try: package.rmdir()
                except OSError: remaining.append(str(package))
            for filename in ('vsa-model-verified.json', 'vsa-nodes-verified.json'):
                (root/'outputs/runtime'/filename).unlink(missing_ok=True)
            with InterProcessLock(marker.with_suffix('.lock'), 20):
                state = read(marker)
                state.update(cleanup_done=True, cleanup_removed=removed, cleanup_preserved=remaining)
                atomic_json(marker, state)
            return state
    except (OSError, ValueError, TimeoutError, RuntimeError) as error:
        return {'cleanup_done': False, 'cleanup_reason': str(error)}


def startup_maintenance(root, client):
    """后台清理不阻塞网页；忙碌及Windows文件占用时延后。"""
    ensure_policy(root)
    if not read(Path(root)/'config/h3-auto-acceleration.json').get('applied_mode'):
        return
    for _ in range(120):
        result = cleanup_retired_vsa(root, client)
        if result.get('cleanup_done'):
            return
        time.sleep(5)
    logging.info('VSA cleanup deferred until next startup: %s', result.get('cleanup_reason'))
