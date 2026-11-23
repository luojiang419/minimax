"""FastH3 VSA 四步文生音视频：模型准备与严格工作流契约。"""
from __future__ import annotations

import hashlib
import json
import struct
import tempfile
from pathlib import Path

from .clone_depth_runtime import check_canceled, download_verified, matches, safe_extract
from .process_lock import InterProcessLock

VSA_MODE = 'vsa_4step'
VSA_NODE = 'FastH3VSAPatch'
VSA_MODEL = 'minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors'


def prepare_dependencies(root: Path, comfy_dir: Path, emit=lambda *_: None,
                         before_install=lambda: None, canceled=lambda: False) -> bool:
    """仅恢复 VSA 的纯源码节点，复用已公开不可变包，不改写共有核心或 Python。"""
    from .h3_dependencies import _copy_verified, _paths, _valid_tree
    root, comfy_dir = root.resolve(), comfy_dir.resolve()
    if comfy_dir != root / 'vendor/ComfyUI' or not (comfy_dir / 'main.py').is_file():
        return False
    manifest = json.loads((root / 'scripts/h3-vsa-models.json').read_text(encoding='utf-8'))
    spec = manifest['nodes']
    entries = list(_paths(spec))
    required = {'__init__.py', 'nodes.py', 'vsa.py', 'LICENSE'}
    prefix = 'custom_nodes/minimax_fasth3_vsa/'
    if (not entries or any(not name.startswith(prefix) for name, _ in entries)
            or not {prefix + name for name in required} <= dict(entries).keys()
            or not spec['urls'] or not all(url.startswith('https://modelscope.cn/models/') for url in spec['urls'])):
        raise ValueError('FastH3 VSA 节点清单无效')
    runtime = root / 'outputs/runtime'
    with InterProcessLock(runtime / 'h3-dependencies.lock', timeout_seconds=1200):
        check_canceled(canceled)
        if _valid_tree(comfy_dir, spec):
            return False
        emit(0, '首次使用 VSA，正在从魔塔补齐专用节点')
        # 与完整依赖共用同一已发布归档缓存，但只校验并复制 VSA 源码。
        archive = download_verified(spec['urls'], runtime / 'h3-downloads' / spec['version'] / 'nodes.zip',
                                    spec, emit, canceled)
        with tempfile.TemporaryDirectory(prefix='vsa-install-', dir=runtime) as directory:
            staging = Path(directory)
            safe_extract(archive, staging, emit, canceled)
            if not _valid_tree(staging, spec):
                raise ValueError('FastH3 VSA 节点解压校验失败')
            check_canceled(canceled)
            before_install()
            _copy_verified(staging, comfy_dir, entries)
        emit(100, 'VSA 专用节点已就绪')
        return True


def validate_request(req, extra_lora: bool = False) -> None:
    if (req.mode != 'keyframes' or req.first_frame or req.last_frame or req.reference_images
            or req.reference_videos or req.reference_audios or req.depth_control or req.control_video):
        raise ValueError('VSA 四步预览仅支持文生音视频；首尾帧、多参考和深度控制请切换其他加速方案')
    if extra_lora:
        raise ValueError('VSA 四步预览使用专用蒸馏模型，请先关闭额外 LoRA')


def validate_prompt(prompt: dict) -> None:
    def require(value, message):
        if not value:
            raise ValueError('VSA 加载校验失败：' + message)

    def linked(link):
        require(isinstance(link, list) and len(link) == 2 and link[1] == 0, '模型连接无效')
        node = prompt.get(str(link[0]), {})
        require(bool(node), '模型连接缺失')
        return node

    forbidden = {'LoraLoaderModelOnly', 'PathchSageAttentionKJ', 'H3MemoryOptimization',
                 'H3SparseAttention', 'H3SparseAttentionAdvanced', 'MiniMaxCloneDepthControlApply'}
    require(not any(n.get('class_type') in forbidden for n in prompt.values()), '不可叠加其他注意力补丁或 LoRA')
    conditions = [n for n in prompt.values() if n.get('class_type') in {'MiniMaxH3ImageToVideo', 'MiniMaxH3ReferenceToVideo'}]
    require(len(conditions) == 1 and conditions[0]['class_type'] == 'MiniMaxH3ImageToVideo', '仅支持文生音视频')
    require(not any(k in conditions[0]['inputs'] for k in ('first_frame', 'last_frame')), '不支持首尾帧')
    samplers = [n for n in prompt.values() if n.get('class_type') == 'SamplerCustomAdvanced']
    require(bool(samplers), '缺少采样器')
    for sampler in samplers:
        inputs = sampler['inputs']
        guider = linked(inputs.get('guider'))
        require(guider.get('class_type') == 'BasicGuider', '引导器不匹配')
        patch = linked(guider['inputs'].get('model'))
        require(patch.get('class_type') == VSA_NODE, 'VSA 未连接采样主模型')
        config = patch['inputs']
        require(config.get('keep_percent') == 10.0 and config.get('min_tokens') == 0
                and config.get('failure_mode') == 'error'
                and config.get('allow_unsupported_conditioning') is False, '必须启用严格 VSA 与训练时的 10% 保留比例')
        base = linked(config.get('model'))
        require(base.get('class_type') == 'UNETLoader' and base['inputs'].get('unet_name') == VSA_MODEL, '必须使用匹配的 FastH3 VSA 权重')
        schedule = linked(inputs.get('sigmas'))['inputs']
        require(schedule.get('steps') == 4 and schedule.get('scheduler') == 'simple'
                and schedule.get('denoise') == 1.0, '必须使用完整四步 simple 调度')
        require(linked(inputs.get('sampler'))['inputs'].get('sampler_name') == 'res_multistep', '采样算法不匹配')


def _check_gates(path: Path) -> None:
    with path.open('rb') as stream:
        size = struct.unpack('<Q', stream.read(8))[0]
        if not 0 < size <= 64 * 1024 * 1024:
            raise ValueError('FastH3 权重头信息损坏')
        header = json.loads(stream.read(size))
    missing = [i for i in range(50) if not any(k.endswith(f'blocks.{i}.attn.to_gate_compress.weight') for k in header)]
    if missing:
        raise ValueError('FastH3 VSA gate 权重不完整，不能使用普通 H3 权重替代')


def prepare_model(root: Path, comfy_dir: Path, emit=lambda *_: None, canceled=lambda: False) -> bool:
    manifest = json.loads((root / 'scripts/h3-vsa-models.json').read_text(encoding='utf-8'))
    if manifest.get('schema') != 1 or manifest.get('filename') != VSA_MODEL:
        raise ValueError('FastH3 VSA 模型清单无效')
    target = comfy_dir / 'models/diffusion_models' / VSA_MODEL
    marker = root / 'outputs/runtime/vsa-model-verified.json'

    def signature():
        stat = target.stat()
        return {'path': str(target.resolve()), 'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns,
                'manifest': hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()}

    with InterProcessLock(root / 'outputs/runtime/vsa-model.lock', timeout_seconds=6 * 3600):
        try:
            if json.loads(marker.read_text(encoding='utf-8')) == signature():
                return False
        except (OSError, ValueError):
            pass
        changed = not matches(target, manifest, canceled, emit)
        if changed:
            emit(0, '首次使用 VSA，正在准备专用模型（约 22.9 GB，支持断点续传）')
            download_verified(manifest['urls'], target, manifest,
                              lambda percent, message: emit(percent, message.replace('魔搭下载', 'VSA 模型下载')),
                              canceled)
        _check_gates(target)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps(signature()), encoding='utf-8')
        return changed
