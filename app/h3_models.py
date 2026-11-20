"""按实际 H3 工作流补齐基础权重；复用魔塔文件，不安装未使用的模型。"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from .clone_depth_runtime import check_canceled, download_verified, matches
from .process_lock import InterProcessLock

MODEL_FILES = {
    'diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors',
    'diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors',
    'text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
    'vae/minimax_h3_video_vae_fp16.safetensors',
    'vae/minimax_h3_audio_vae_fp32.safetensors',
    'loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors',
}
LOADERS = {
    'UNETLoader': ('unet_name', 'diffusion_models'),
    'CLIPLoader': ('clip_name', 'text_encoders'),
    'VAELoader': ('vae_name', 'vae'),
    'LoraLoaderModelOnly': ('lora_name', 'loras'),
}


def load_manifest(root: Path) -> dict:
    manifest = json.loads((root / 'scripts/h3-models.json').read_text(encoding='utf-8'))
    if (manifest.get('schema') != 1
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', manifest.get('version', ''))
            or set(manifest.get('models', {})) != MODEL_FILES):
        raise ValueError('H3 模型清单必须包含完整的基础权重快照')
    for name, spec in manifest['models'].items():
        if (type(spec.get('size')) is not int or spec['size'] <= 0
                or not re.fullmatch(r'[0-9a-f]{64}', spec.get('sha256', ''))
                or not spec.get('urls')):
            raise ValueError('H3 模型缺少大小、SHA-256 或魔塔地址：' + name)
        for url in spec['urls']:
            parsed = urlsplit(url)
            if (parsed.scheme != 'https' or parsed.netloc != 'modelscope.cn'
                    or parsed.query or parsed.fragment
                    or not re.fullmatch(r'/models/Comfy-Org/MiniMax-H3/resolve/[0-9a-f]{40}/' + re.escape(name), parsed.path)):
                raise ValueError('H3 基础权重必须使用魔塔固定 revision 地址：' + name)
    return manifest


def required_models(prompt: dict, manifest: dict) -> list[str]:
    names = set()
    for node in prompt.values():
        loader = LOADERS.get(node.get('class_type'))
        if loader:
            field, directory = loader
            filename = node.get('inputs', {}).get(field)
            if isinstance(filename, str):
                name = directory + '/' + filename
                if name in manifest['models']:
                    names.add(name)
    return sorted(names)


def prepare_models(root: Path, comfy_dir: Path, prompt: dict, emit=lambda *_: None,
                   canceled=lambda: False) -> bool:
    """调用方确认后端归属；未知/外部模型不从默认清单下载替代品。"""
    manifest = load_manifest(root)
    names = required_models(prompt, manifest)
    if not names:
        return False
    import os
    if os.environ.get('MINIMAX_PORTABLE_NODE') == '1':
        from .portable_models import prepare_models as prepare_portable
        return prepare_portable(root, comfy_dir/'models', manifest['models'], names, emit, canceled)
    runtime = root / 'outputs/runtime'
    while True:
        check_canceled(canceled)
        lock = InterProcessLock(runtime / 'h3-models.lock', timeout_seconds=1)
        try:
            lock.__enter__()
            break
        except TimeoutError:
            emit(0, '等待其他任务补齐 H3 基础模型')
    changed = False
    try:
        model_root = (comfy_dir / 'models').resolve()
        for index, name in enumerate(names):
            check_canceled(canceled)
            spec = manifest['models'][name]
            target = model_root / name
            if not target.resolve().is_relative_to(model_root):
                raise ValueError('模型路径指向工作台模型目录之外，请通过外部模型管理配置：' + name)

            def progress(percent, message, index=index):
                emit(round((index * 100 + percent) / len(names)), message)

            if not matches(target, spec, canceled, progress):
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + '.part')
                remaining = max(0, spec['size'] - (part.stat().st_size if part.is_file() else 0))
                if shutil.disk_usage(target.parent).free < remaining:
                    raise RuntimeError('磁盘空间不足，无法补齐 H3 模型：' + target.name)
                progress(0, '正在从魔塔补齐 H3 模型：' + target.name)
                download_verified(spec['urls'], target, spec, progress, canceled)
                changed = True
        check_canceled(canceled)
        emit(100, 'H3 基础模型已齐全，正在继续生成')
        return changed
    finally:
        lock.__exit__(None, None, None)
