"""外部模型索引与只读路径桥接。仅读取权重头，不加载 GPU、不下载或复制权重。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import struct
import tempfile
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = {
    'minimax-image': {'name': 'MiniMaxImage', 'roles': {'model': '主模型', 'clip': '文本编码器', 'vae': 'VAE'}},
    'qwen21': {'name': 'Qwen2.1', 'roles': {'model': '主模型', 'clip': '文本编码器', 'vae': 'VAE'}},
    'zimage': {'name': 'ZImage', 'roles': {'model': '主模型', 'clip': '文本编码器', 'vae': 'VAE'}},
    'krea2': {'name': 'Krea2', 'roles': {'model': '主模型', 'clip': '文本编码器', 'vae': 'VAE', 'style': '风格参考 LoRA（可选）'}},
    'h3': {'name': 'H3', 'roles': {'model': 'FL2VA 主模型', 'ref_model': 'Ref2VA 主模型', 'clip': '文本编码器',
                              'vae': '视频 VAE', 'audio_vae': '音频 VAE', 'turbo': 'Turbo LoRA'}},
    'moss': {'name': 'MOSS', 'roles': {'model': '主模型', 'clip': '文本编码器', 'vae': 'VAE'}},
}
CATEGORIES = {'model': 'diffusion_models', 'ref_model': 'diffusion_models', 'clip': 'text_encoders',
              'vae': 'vae', 'audio_vae': 'vae', 'turbo': 'loras', 'lora': 'loras', 'style': 'loras'}


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.stem, suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def clean_path(value):
    if not isinstance(value, str) or len(value) > 32768:
        raise ValueError('模型路径必须是文本')
    return value.strip().strip('"')


def defaults():
    return {family: {'path': '', 'components': {}, 'lora_path': '', 'loras': [], 'sources': [], 'default_roles': []} for family in FAMILIES}


def load_settings(root: Path = ROOT):
    path = root / 'config/external-models.json'
    if not path.exists():
        return defaults()
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema') != 1:
        raise ValueError('外部模型配置版本不受支持')
    return {**defaults(), **data['models']}


@lru_cache(maxsize=1024)
def _header(filename: str, size: int, mtime: int):
    path = Path(filename)
    with path.open('rb') as stream:
        prefix = stream.read(8)
        if path.suffix.lower() == '.gguf':
            if prefix[:4] != b'GGUF' or struct.unpack('<I', prefix[4:])[0] not in (2, 3):
                raise ValueError('GGUF 文件头无效')
            counts = stream.read(16)
            if len(counts) != 16 or struct.unpack('<Q', counts[:8])[0] == 0:
                raise ValueError('GGUF 权重不完整')
            return {}, ''
        if len(prefix) != 8:
            raise ValueError('权重文件不完整')
        length = struct.unpack('<Q', prefix)[0]
        if not 2 <= length <= min(64 * 1024 * 1024, size - 8):
            raise ValueError('safetensors 文件头无效或未下载完成')
        data = json.loads(stream.read(length))
    if not isinstance(data, dict):
        raise TypeError('safetensors 文件头不是有效对象')
    tensors = {k: v for k, v in data.items() if k != '__metadata__'}
    if not tensors or not all(isinstance(v, dict) and 'shape' in v and 'data_offsets' in v for v in tensors.values()):
        raise ValueError('未发现有效权重张量')
    for value in tensors.values():
        start, end = value['data_offsets']
        if not 0 <= start <= end <= size - length - 8:
            raise ValueError('权重数据不完整')
    metadata = json.dumps(data.get('__metadata__', {})).lower()
    return tensors, metadata


def identify(path: Path, family: str):
    """只接受可识别的 ComfyUI 单文件权重；不执行 pickle/远程代码。"""
    stat = path.stat()
    tensors, metadata = _header(str(path), stat.st_size, stat.st_mtime_ns)
    keys = '\n'.join(tensors)
    name = path.name.lower().replace('-', '_')
    if family == 'minimax-image':
        if 'video_patch_proj.weight' in keys and 'audio_patch_proj.weight' not in keys:
            return ['model']
        if 'minimax_h3_image_vae' in name and 'decoder.x_embedder.weight' in keys:
            return ['vae']
        return ['clip'] if 'clip' in identify(path, 'h3') else []
    lora = any(token in keys.lower() for token in ('lora_a', 'lora_b', 'lora_down', 'lora_up')) or 'lora' in metadata
    if lora or 'lora' in name or ('h3' in name and 'turbo' in name):
        known_family = ('h3' if 'h3' in name or 'minimax' in name else
                        'moss' if 'moss' in name else
                        'krea2' if re.search(r'krea_?2', name) else
                        'qwen21' if 'qwen_image' in name or 'qwen-image' in metadata else None)
        if known_family and known_family != family:
            return []
        if family == 'krea2' and 'krea2_style_reference' in name:
            return ['style', 'lora']
        if family == 'h3' and 'turbo' in name:
            return ['turbo']
        # LoRA 目录允许自定义名称，架构兼容性由所选模型的原生加载器检查。
        return ['lora']
    if 'linear_attn' in keys and family != 'moss':
        return []  # Qwen3.5 9B 不得按嵌入宽度误认作 Qwen2.1 的 8B 编码器。
    if family == 'moss':
        if re.search(r'qwen3[._]5.*9b', name):
            return ['clip']
        if name.startswith('flux2') and 'vae' in name:
            return ['vae']
        if 'moss' in name and not any(token in name for token in ('vae', 'clip', 'text', 'lora')):
            return ['model']
        if 'final_linear_video.weight' in keys and 'text_embedder.blocks.0' in keys:
            return ['model']
        if 'linear_attn' in keys:
            return ['clip']
        return []
    detected = None
    if 'txtfusion.projector.weight' in keys:
        detected = 'krea2'
    elif 'cap_embedder.1.weight' in keys and 'context_refiner.0.attention' in keys:
        detected = 'zimage'
    elif 'txt_in.text_norm.weight' in keys and 'transformer_blocks.0.attn.norm_q.weight' in keys:
        detected = 'qwen21'
    elif 'video_patch_proj.weight' in keys and 'audio_patch_proj.weight' in keys:
        detected = 'h3'
    if detected:
        if detected == 'h3' and 'to_gate_compress' in keys:
            return []  # learned VSA 专用权重由对应加速方案严格管理。
        if detected != family:
            return []
        return ['ref_model' if family == 'h3' and 'ref2va' in name else 'model']
    if family == 'zimage':
        if 'decoder.mid.attn_1.q.weight' in keys and 'encoder.down.0.block.0.conv1.weight' in keys:
            return ['vae']
        if 'z_image' in name or 'moody_pro' in name or 'moody_real' in name or 'moodypornmix' in name:
            if not any(token in name for token in ('vae', 'qwen', 'text')):
                return ['model']
        if re.search(r'qwen_?3_?4b', name):
            return ['clip']
        if name == 'ae.safetensors':
            return ['vae']
    vae_family, vae_role = None, 'vae'
    if 'decoder.upsamples.0.upsamples.0.residual.2.weight' in tensors:
        shape = tensors.get('decoder.head.2.weight', {}).get('shape', [])
        if len(shape) >= 3 and shape[2] == 1:
            vae_family = 'qwen21'
    elif 'decoder.middle.0.residual.0.gamma' in tensors:
        vae_family = 'krea2'  # 原生 16 通道 Wan2.1 / Qwen-Image VAE。
    if 'decoder.transformer_blocks.0.scale1' in tensors and 'encoder.down.5.block.0.conv1.weight' in tensors:
        vae_family = 'h3'
    if 'pre_block.attn.zero_k_bias' in tensors:
        vae_family, vae_role = 'h3', 'audio_vae'
    if vae_family:
        return [vae_role] if vae_family == family else []
    # 区分专用文本编码器及 VAE，避免把 Qwen3-VL 的 4B/8B/32B 混用。
    if family == 'krea2':
        if re.search(r'(qwen.?3.?vl.*4b|krea.?2.*(?:clip|text))', name):
            return ['clip']
        if re.fullmatch(r'qwen_image_vae(?:_.*)?\.safetensors', name):
            return ['vae']
        if re.search(r'krea_?2', name) and not any(t in name for t in ('vae', 'clip', 'text', 'style', 'darkbrush')):
            return ['model']
    if family == 'qwen21':
        if re.search(r'qwen.?3.?vl.*8b', name):
            return ['clip']
        if 'qwen' in name and 'vae' in name and re.search(r'2[._]1', name):
            return ['vae']
        if re.search(r'qwen_?image_?2[._]?1', name) and not any(t in name for t in ('vae', 'clip', 'text')):
            return ['model']
    if family == 'h3':
        if ('h3' in name or 'minimax' in name) and 'vae' in name:
            return ['audio_vae' if 'audio' in name else 'vae']
        if ('h3' in name or 'minimax' in name) and ('qwen' in name or 'text' in name):
            return ['clip']
        if 'h3' in name and 'ref2va' in name:
            return ['ref_model']
        if 'h3' in name and ('fl2va' in name or 'fl2v' in name):
            return ['model']
    # 改名后的编码器可由词嵌入维度识别（4B=2560，8B=4096，32B=5120）。
    for key, value in tensors.items():
        if key.endswith(('embed_tokens.weight', 'token_embedding.weight')):
            shape = value['shape']
            if len(shape) == 2 and shape[1] == {'krea2': 2560, 'qwen21': 4096, 'h3': 5120, 'zimage': 2560, 'moss': 4096}[family]:
                return ['clip']
    return []


def walk_weights(value: str, warnings: list):
    if not value:
        return []
    selected = Path(value).expanduser().resolve()
    if not selected.exists():
        warnings.append('路径不存在：' + str(selected))
        return []
    directory = selected.parent if selected.is_file() else selected
    if selected.is_file():
        # ComfyUI 的单文件选择同时查找同一 models 根下的编码器/VAE。
        for parent in selected.parents:
            if parent.name.lower() in {'model', 'models'}:
                directory = parent
                break
    found = []
    def on_error(error):
        warnings.append('部分目录无法读取：' + str(error.filename))
    for current, dirs, files in os.walk(directory, followlinks=False, onerror=on_error):
        dirs[:] = sorted(d for d in dirs if not (Path(current) / d).is_symlink()
                         and not getattr(Path(current) / d, 'is_junction', lambda: False)())
        for name in sorted(files):
            path = Path(current) / name
            if path.suffix.lower() in {'.safetensors', '.gguf'}:
                found.append(path.resolve())
    if selected.is_file() and selected.suffix.lower() not in {'.safetensors', '.gguf'}:
        warnings.append('当前仅支持 ComfyUI 单文件 safetensors/GGUF；不支持分片、Diffusers 目录或 pickle 权重')
    return found


def inspect_family(family: str, settings=None, root: Path = ROOT, *, scan=True, directory_files=None):
    if family not in FAMILIES:
        raise ValueError('不支持的模型类型')
    settings = settings or load_settings(root)[family]
    warnings, candidates = [], {role: [] for role in FAMILIES[family]['roles']}
    candidates['lora'] = []
    paths = list(directory_files) if directory_files is not None else walk_weights(clean_path(settings.get('path', '')), warnings) if scan else []
    lora_paths = walk_weights(clean_path(settings.get('lora_path', '')), warnings) if scan else []
    for source in settings.get('sources', []):
        source = Path(source)
        paths.extend([source] if source.is_file() else walk_weights(str(source), warnings))
    paths = sorted(set(paths + lora_paths + [Path(p) for p in settings.get('components', {}).values() if p]
                       + [Path(item['path']) for item in settings.get('loras', [])]))
    for path in paths:
        try:
            for role in identify(path, family):
                if role in candidates:
                    candidates[role].append({'path': str(path), 'name': path.name, 'size': path.stat().st_size})
        except (OSError, ValueError, TypeError, KeyError, struct.error) as error:
            warnings.append(f'{path.name}：{error}')
    components, ambiguous = {}, []
    for role, items in candidates.items():
        if role == 'lora':
            continue
        if role in settings.get('default_roles', []):
            continue
        selected = settings.get('components', {}).get(role)
        if not selected and settings.get('path'):
            explicit = str(Path(settings['path']).expanduser().resolve())
            if any(item['path'] == explicit for item in items):
                selected = explicit
        if selected:
            if any(item['path'] == selected for item in items):
                components[role] = selected
            else:
                warnings.append(f'{FAMILIES[family]["roles"][role]}：指定组件已丢失或不兼容，请重新选择')
        elif len(items) == 1:
            components[role] = items[0]['path']
        elif len(items) > 1:
            ambiguous.append(role)
    missing = [r for r in FAMILIES[family]['roles'] if r not in components and r not in {'turbo', 'style'}]
    if family == 'h3':
        missing = []  # H3 未覆盖的组件沿用默认，可单独替换编码器/VAE。
    configured = bool(settings.get('path') or settings.get('components'))
    detected = any(items for role, items in candidates.items() if role != 'lora')
    message = ('发现多个候选，请选择具体组件' if ambiguous else
               '已识别，缺少：' + '、'.join(FAMILIES[family]['roles'][r] for r in missing) if detected and missing else
               '模型组件已就绪' if detected else '未发现模型' if configured else
               '未配置 · 请指定本地权重' if family == 'krea2' else '使用工作台默认模型')
    return {'family': family, 'name': FAMILIES[family]['name'], 'roles': FAMILIES[family]['roles'],
            'settings': {**settings, 'components': components}, 'candidates': candidates,
            'missing': missing, 'ambiguous': ambiguous, 'ready': detected and not missing and not ambiguous,
            'message': message, 'warnings': warnings}


def normalize_sources(values):
    if not isinstance(values, list) or len(values) > 256:
        raise ValueError('一次最多引用 256 个模型文件或目录')
    return list(dict.fromkeys(str(Path(clean_path(value)).expanduser().resolve()) for value in values if clean_path(value)))


def remember_library(path: Path, root: Path):
    from .process_lock import InterProcessLock
    file = root / 'outputs/runtime/external-model-libraries.json'
    with InterProcessLock(file.with_suffix('.lock'), 30):
        try:
            paths = json.loads(file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            paths = []
        value = str(path.resolve())
        atomic_json(file, list(dict.fromkeys([value, *paths]))[:32])


def resolve_dropped_files(files, root: Path):
    if not isinstance(files, list) or len(files) > 256:
        raise ValueError('一次最多拖入 256 个模型文件')
    try:
        libraries = json.loads((root / 'outputs/runtime/external-model-libraries.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        libraries = []
    for setting in load_settings(root).values():
        libraries.extend([setting.get('path', ''), setting.get('lora_path', ''), *setting.get('sources', []),
                          *setting.get('components', {}).values(), *[l['path'] for l in setting.get('loras', [])]])
    libraries.append(str(root / 'vendor/ComfyUI/models'))
    indexed = set()
    for source in set(libraries):
        if source:
            path = Path(source)
            indexed.update([path.resolve()] if path.is_file() else walk_weights(source, []))
    paths, unresolved = [], []
    for file in files:
        name, size, digest = file.get('name'), file.get('size'), file.get('header_sha256', '')
        if not isinstance(name, str) or Path(name).name != name or not isinstance(size, int) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('拖入文件的识别信息无效')
        matches = []
        for path in indexed:
            if path.name == name and path.stat().st_size == size:
                with path.open('rb') as stream:
                    if hashlib.sha256(stream.read(65536)).hexdigest() == digest:
                        matches.append(str(path))
        if matches:
            paths.extend(matches)
        else:
            unresolved.append(name)
    return list(dict.fromkeys(paths)), unresolved


def import_model_paths(args: dict, root: Path):
    paths = normalize_sources(args.get('paths', []))
    resolved, unresolved = resolve_dropped_files(args.get('files', []), root) if args.get('files') else ([], [])
    paths = normalize_sources(paths + resolved)
    if not paths:
        return {'models':[], 'unresolved':unresolved, 'message':'无法定位原文件：' + '、'.join(unresolved) + '。请先选择或粘贴这些文件在服务主机上的模型库目录，再拖入引用'}
    for value in paths:
        if not Path(value).exists():
            raise ValueError('引用路径不存在于服务主机：' + value)
    family, role = args.get('family'), args.get('role')
    if family is not None and family not in FAMILIES:
        raise ValueError('不支持的模型类型')
    if role is not None and role not in {**FAMILIES.get(family, {}).get('roles', {}), 'lora': 'LoRA'}:
        raise ValueError('不支持的组件类型')
    settings = args.get('settings') or load_settings(root)
    models = []
    incoming = set()
    for path in paths:
        source = Path(path)
        incoming.update([source] if source.is_file() else walk_weights(path, []))
        if source.is_dir():
            remember_library(source, root)
    for key in ([family] if family else FAMILIES):
        old = settings.get(key, defaults()[key])
        current = {**old, 'components': dict(old.get('components', {})),
                   'sources': normalize_sources(old.get('sources', []) + paths)}
        result = inspect_family(key, current, root)
        accepted = {r: [f['path'] for f in items if Path(f['path']) in incoming] for r, items in result['candidates'].items()}
        if family and role:
            if not accepted[role] and paths:
                raise ValueError('拖入文件不是兼容的' + (FAMILIES[key]['roles'].get(role) or 'LoRA'))
            if role == 'lora':
                current['loras'] = [*old.get('loras', [])]
                existing = {l['path'] for l in current['loras']}
                current['loras'] += [{'path':v, 'strength':1} for v in accepted[role] if v not in existing]
            elif len(accepted[role]) == 1:
                current['components'][role] = accepted[role][0]
                current['default_roles'] = [r for r in current.get('default_roles', []) if r != role]
            result = inspect_family(key, current, root)
        if family or any(values for r, values in accepted.items() if r != 'lora'):
            models.append(result)
    message = ('已引用并识别，按组件下拉选择，保存后生效' if models else '未发现支持的组件；LoRA 请拖到对应模型的 LoRA 区域')
    if unresolved:
        message += '；无法定位：' + '、'.join(unresolved) + '。请先选择或粘贴这些文件在服务主机上的模型库目录，再拖入引用'
    return {'models':models, 'unresolved':unresolved, 'message':message}


def inspect_directory(value: str, root: Path = ROOT, settings=None):
    path = Path(clean_path(value)).expanduser().resolve()
    if not clean_path(value) or not path.is_dir():
        raise ValueError('请选择存在的模型目录（model/models 或其上级目录）')
    remember_library(path, root)
    warnings = []
    files = walk_weights(str(path), warnings)
    models, recognized = [], set()
    for family in FAMILIES:
        previous = (settings or {}).get(family, defaults()[family])
        config = {**previous, 'path': str(path), 'sources': normalize_sources([
            *previous.get('sources', []), *([previous['path']] if previous.get('path') and Path(previous['path']).resolve()!=path else [])])}
        result = inspect_family(family, config, root, directory_files=files)
        component_paths = {item['path'] for role, items in result['candidates'].items() if role != 'lora' for item in items}
        if component_paths:
            models.append(result)
            recognized.update(component_paths)
    return {'path': str(path), 'models': models, 'component_count': len(recognized),
            'file_count': len(files), 'warnings': warnings,
            'message': ('已识别 ' + '、'.join(m['name'] for m in models) + f' · {len(recognized)} 个组件；单一候选已选中，多个候选请确认，保存后生效'
                        if models else '未发现支持的主模型或配套组件；请检查目录与文件格式')}


def save_family(family: str, settings: dict, root: Path = ROOT):
    if family not in FAMILIES or not isinstance(settings, dict):
        raise ValueError('外部模型设置无效')
    data = {'path': clean_path(settings.get('path', '')), 'lora_path': clean_path(settings.get('lora_path', '')),
            'components': {}, 'loras': []}
    for role, value in settings.get('components', {}).items():
        if role not in FAMILIES[family]['roles'] or not value:
            continue
        path = Path(clean_path(value)).expanduser().resolve()
        if role not in identify(path, family):
            raise ValueError('组件不兼容：' + path.name)
        data['components'][role] = str(path)
    for item in settings.get('loras', []):
        path = Path(clean_path(item['path'])).expanduser().resolve()
        strength = float(item.get('strength', 1))
        if not math.isfinite(strength) or not -2 <= strength <= 2:
            raise ValueError('LoRA 强度需为 -2～2')
        if 'lora' not in identify(path, family):
            raise ValueError('未识别为 LoRA：' + path.name)
        data['loras'].append({'path': str(path), 'strength': strength})
    data['sources'] = normalize_sources(settings.get('sources', []))
    data['default_roles'] = [role for role in settings.get('default_roles', []) if family == 'h3' and role in FAMILIES[family]['roles']]
    result = inspect_family(family, data, root)
    if result['ambiguous']:
        raise ValueError('存在多个模型候选，请先选择组件')
    if family == 'h3' and data['path'] and not result['settings']['components'] and not data['default_roles']:
        raise ValueError('H3 未发现可用模型组件，请检查路径；LoRA 请在 LoRA 地址中单独配置')
    data['components'] = result['settings']['components']
    from .process_lock import InterProcessLock
    with InterProcessLock(root / 'outputs/runtime/external-model-settings.lock', 30):
        all_settings = load_settings(root)
        all_settings[family] = data
        atomic_json(root / 'config/external-models.json', {'schema': 1, 'models': all_settings})
    return {**result, 'settings': data}


def alias_path(category: str, path: str, root: Path = ROOT):
    from .process_lock import InterProcessLock
    file = Path(path)
    stat = file.stat()
    token = hashlib.sha256(f'{file}|{stat.st_size}|{stat.st_mtime_ns}'.encode()).hexdigest()[:20]
    alias = f'external/{token}/{file.name}'
    registry = root / 'outputs/runtime/external-model-registry.json'
    with InterProcessLock(registry.with_suffix('.lock'), 30):
        data = json.loads(registry.read_text(encoding='utf-8')) if registry.exists() else {}
        if data.get(category, {}).get(alias) != str(file):
            data.setdefault(category, {})[alias] = str(file)
            atomic_json(registry, data)
    return alias


def apply_models(graph: dict, family: str, root: Path = ROOT, *, settings=None):
    """图仅替换本模型家族的组件；H3 根据当前模式只校验实际用到的组件。"""
    settings = settings if settings is not None else load_settings(root)[family]
    if settings.get('workflow_cfg') is not None:
        for node in graph.values():
            if node.get('class_type') == 'KSampler':
                node['inputs']['cfg'] = settings['workflow_cfg']
    from .workflow_recipes import apply_single_sampling
    apply_single_sampling(graph, family, settings)
    configured = bool(settings.get('path') or settings.get('components'))
    if family == 'h3' and settings.get('path') and not settings.get('components') and not settings.get('default_roles'):
        raise ValueError('H3 未发现模型组件，请重新识别外部模型路径')
    if family == 'krea2' and not configured:
        raise ValueError('Krea2 未发现模型，请在设置 → 模型管理中指定本地权重')
    vsa = family == 'h3' and any(n.get('class_type') == 'FastH3VSAPatch' for n in graph.values())
    if vsa and settings.get('loras'):
        raise ValueError('FastH3 VSA 四步不支持自定义 LoRA，请切换标准或 Turbo 方案')
    for node in list(graph.values()):
        inputs = node.get('inputs', {})
        for field, role in [('unet_name', 'model'), ('clip_name', 'clip'), ('vae_name', 'vae'), ('lora_name', 'turbo')]:
            if field not in inputs or not isinstance(inputs[field], str):
                continue
            original = inputs[field].lower()
            if family == 'h3':
                if vsa and field in {'unet_name', 'lora_name'}:
                    continue  # VSA 固定匹配的专用蒸馏主模型。
                if field == 'unet_name' and 'ref2va' in original:
                    role = 'ref_model'
                if field == 'vae_name' and 'audio' in original:
                    role = 'audio_vae'
                if field == 'lora_name' and 'turbo' not in original:
                    continue
                if field == 'clip_name' and 'heretic' in original:
                    continue
            if not configured:
                continue
            path = settings['components'].get(role)
            if family == 'h3' and not path:
                continue  # H3 允许仅覆盖一个组件，其余继续使用工作台默认值。
            if role == 'turbo' and not path:
                continue  # 未指定外部 Turbo 时沿用已有加速配置，不下载替代权重。
            if not path or not Path(path).is_file():
                raise ValueError(f'{FAMILIES[family]["name"]} 未发现模型组件：{FAMILIES[family]["roles"][role]}；请重新识别目录')
            inputs[field] = alias_path(CATEGORIES[role], path, root)
            if field == 'unet_name':
                node['class_type'] = 'UnetLoaderGGUF' if path.lower().endswith('.gguf') else 'UNETLoader'
                if node['class_type'] == 'UNETLoader':
                    inputs['weight_dtype'] = 'default'
                else:
                    inputs.pop('weight_dtype', None)
            if field == 'clip_name':
                node['class_type'] = 'CLIPLoaderGGUF' if path.lower().endswith('.gguf') else 'CLIPLoader'
    if family == 'h3' and settings.get('loras'):
        bases = [key for key, node in graph.items() if node.get('class_type') in {'UNETLoader', 'UnetLoaderGGUF'}]
        for base in bases:
            link = [base, 0]
            additions = {}
            for index, item in enumerate(settings['loras']):
                if not Path(item['path']).is_file():
                    raise ValueError('H3 LoRA 文件已丢失：' + item['path'])
                key = f'external_lora_{base}_{index}'
                additions[key] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {
                    'model': link, 'lora_name': alias_path('loras', item['path'], root), 'strength_model': item['strength']}}
                link = [key, 0]
            for node in graph.values():
                for field, value in node.get('inputs', {}).items():
                    if value == [base, 0]:
                        node['inputs'][field] = link
            graph.update(additions)
    if family != 'h3' and settings.get('loras'):
        model_link = ['1', 0]
        for index, item in enumerate(settings['loras']):
            if family == 'krea2' and '12' in graph and item['path'] == settings['components'].get('style'):
                continue
            node_id = str(900 + index)
            graph[node_id] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {
                'model': model_link, 'lora_name': alias_path('loras', item['path'], root), 'strength_model': item['strength']}}
            model_link = [node_id, 0]
        # Qwen 缓存与 Krea 的采样器均在 LoRA 链之后。
        if family == 'qwen21':
            graph['9']['inputs']['model'] = model_link
        elif family == 'zimage':
            graph['11']['inputs']['model'] = model_link
        else:
            graph['12' if '12' in graph else '6']['inputs']['model'] = model_link
    if family == 'krea2' and '12' in graph:
        path = settings['components'].get('style')
        if not path or not Path(path).is_file():
            raise ValueError('Krea2 风格参考需要 krea2_style_reference LoRA，请在模型管理中指定；也可移除参考图使用文生图')
        previous = graph['12']['inputs']['model']
        graph['899'] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {
            'model': previous, 'lora_name': alias_path('loras', path, root), 'strength_model': 1.0}}
        graph['12']['inputs']['model'] = ['899', 0]
    return graph


def command(command: str, args: dict, root: Path = ROOT):
    if command == 'reset_external_models':
        from .process_lock import InterProcessLock
        with InterProcessLock(root / 'outputs/runtime/external-model-settings.lock', 30):
            atomic_json(root / 'config/external-models.json', {'schema': 1, 'models': defaults()})
        return {'models': [inspect_family(f, settings=defaults()[f], root=root, scan=False) for f in FAMILIES]}
    if command == 'import_external_model_paths':
        return import_model_paths(args, root)
    if command == 'scan_external_model_directory':
        return inspect_directory(args.get('path', ''), root, args.get('settings'))
    if command == 'get_external_models':
        return {'models': [inspect_family(f, root=root) for f in FAMILIES]}
    if command == 'scan_external_models':
        return inspect_family(args['family'], args['settings'], root)
    if command == 'save_external_models':
        try:
            return save_family(args['family'], args['settings'], root)
        except OSError as error:
            raise ValueError('无法读取模型文件，请重新识别目录：' + str(error)) from error
    raise KeyError(command)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('command')
    parser.add_argument('args', nargs='?', default='{}')
    options = parser.parse_args()
    print(json.dumps(command(options.command, json.loads(options.args)), ensure_ascii=False))
