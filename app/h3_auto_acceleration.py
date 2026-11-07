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

POLICY_VERSION = 1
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
        nonlocal_client = desktop and (settings.get('generation_engine', 'local') != 'local' or settings.get('compute_node_enabled'))
        if nonlocal_client or not (root/'vendor/ComfyUI/main.py').is_file():
            state = read(marker)
            if state.get('version') != POLICY_VERSION:
                mode = settings.get('acceleration_mode', 'sage_attention')
                retired = mode == 'vsa_4step'
                if mode == 'vsa_4step':
                    mode = 'sage_attention'
                    settings.update(acceleration_mode=mode, sage_attention_enabled=True)
                    if not isinstance(settings.get('default_steps', 12), int) or settings.get('default_steps', 12) < 8:
                        settings['default_steps'] = 12
                    atomic_json(settings_path, settings)
                state.update(version=POLICY_VERSION, applied_mode=mode, automatic=False, manual=False, retired_vsa_default=retired,
                             previous_default=read(root/'config/workflow-center.json').get('defaults', {}).get('视频', ''))
                atomic_json(marker, state)
            return {'automatic': False, 'effective_mode': settings.get('acceleration_mode', 'sage_attention')}
        gpu = gpu_memory_total_gb() if vram_gb == 'detect' else vram_gb
        plan = recommendation(gpu)
        state = read(marker)
        defaults = read(root/'config/workflow-center.json').get('defaults', {})
        current = settings.get('acceleration_mode', 'sage_attention')
        migrated = state.get('version') == POLICY_VERSION
        manual = bool(state.get('manual'))
        if migrated and (current != state.get('applied_mode') or defaults.get('视频', '') != state.get('previous_default', '')):
            manual = True
        changed_gpu = plan is not None and state.get('vram_gb') != plan['vram_gb']
        if plan is not None and (not migrated or changed_gpu):
            manual = False
            settings.update(acceleration_mode=plan['acceleration_mode'], sage_attention_enabled=plan['acceleration_mode']=='sage_attention',
                            workbench_reference_model='ref2va')
            steps = settings.get('default_steps', 12)
            if not isinstance(steps, int) or isinstance(steps, bool) or steps < 8:
                settings['default_steps'] = 12
            atomic_json(settings_path, settings)
            state.update(version=POLICY_VERSION, applied_mode=plan['acceleration_mode'],
                         retired_vsa_default=bool(current == 'vsa_4step' or state.get('retired_vsa_default')),
                         previous_default=defaults.get('视频', ''), **plan)
        elif not migrated and current == 'vsa_4step':
            settings.update(acceleration_mode='sage_attention', sage_attention_enabled=True)
            if not isinstance(settings.get('default_steps', 12), int) or settings.get('default_steps', 12) < 8:
                settings['default_steps'] = 12
            atomic_json(settings_path, settings)
            state.update(applied_mode='sage_attention', previous_default=defaults.get('视频', ''))
        state.update(manual=manual, automatic=bool(plan and not manual),
                     effective_mode=settings.get('acceleration_mode', 'sage_attention'))
        if plan is not None:
            state.update(plan)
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
    from .workflow_center import Center
    from .clone_depth_runtime import check_canceled
    center = Center(Path(root))
    for id, expected in pending.items():
        while True:
            check_canceled(canceled)
            item = center.resources()[id]
            if item.get('sha256') != expected.get('sha256') or item.get('bytes') != expected.get('bytes'):
                raise ValueError('工作流模型版本已变化，请重新提交任务')
            if item['ready']:
                if not Path(expected['path']).is_file():
                    raise ValueError('准备模型的位置已变化，请重新提交任务')
                break
            task = item.get('task') or {}
            if task.get('state') in {'failed', 'interrupted', 'paused'}:
                raise ValueError('四步工作流模型准备未完成：' + (task.get('error') or item['state']))
            percent = int(100 * task.get('downloaded', 0) / max(1, task.get('total') or item['bytes']))
            emit(percent, '正在自动准备四步多参考模型：' + item['name'])
            time.sleep(0.5)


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
