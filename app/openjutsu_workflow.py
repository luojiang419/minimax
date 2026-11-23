"""Openjutsu工作流的原生Python适配；保留上游SAM跟踪和H3上下文循环。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path

from .config import ROOT_DIR
from .openjutsu_region import apply_region, keyframes

KINDS = ('simple', 'advanced', 'advanced_maxq', 'object', 'mask', 'face', 'color')
DEFAULTS = {
    'model': 'minimax_h3_ref2va_pruned_int8_convrot.safetensors',
    'describer': 'qwen3vl_8b_int8_convrot.safetensors',
    'text_encoder': 'qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
    'video_vae': 'minimax_h3_video_vae_fp16.safetensors',
    'audio_vae': 'minimax_h3_audio_vae_fp32.safetensors',
    'lora': 'minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors',
}
MODEL_INPUTS = {'UNETLoader': ('unet_name', 'diffusion_models'), 'CLIPLoader': ('clip_name', 'text_encoders'),
                'VAELoader': ('vae_name', 'vae'), 'LoraLoaderModelOnly': ('lora_name', 'loras'),
                'CheckpointLoaderSimple': ('ckpt_name', 'checkpoints'), 'SAMLoader': ('model_name', 'sams')}


def title(graph, name):
    ids = [key for key, node in graph.items() if node.get('_meta', {}).get('title') == name]
    if len(ids) != 1:
        raise ValueError(f'克隆工作流节点不匹配：{name}')
    return ids[0]


def link(value):
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) and type(value[1]) is int


def number(data, key, default, minimum, maximum, integer=False):
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'{key}必须为有效数字')
    if not minimum <= value <= maximum or integer and int(value) != value:
        raise ValueError(f'{key}须在{minimum}至{maximum}之间' + ('且为整数' if integer else ''))
    return int(value) if integer else float(value)


def normalize(data):
    if not isinstance(data, dict):
        raise ValueError('克隆参数无效')
    kind = data.get('mode', 'simple')
    if kind not in KINDS:
        raise ValueError('克隆模式无效')
    pictures = data.get('pictures', [])
    if not isinstance(pictures, list) or len(pictures) > 4 or any(not isinstance(p, dict) for p in pictures):
        raise ValueError('最多提供4个角色参考')
    required = 1 if kind in ('simple', 'face') else 2 if kind == 'advanced_maxq' else 0
    if required and len(pictures) != required or kind == 'advanced' and not 1 <= len(pictures) <= 4:
        raise ValueError('请为当前模式提供正确数量的角色参考图')
    if kind in ('object', 'mask', 'color') and len(pictures) > (1 if kind == 'object' else 0):
        raise ValueError('当前模式参考图数量无效')
    resolution = data.get('resolution', '480p')
    if resolution not in ('480p', '576p', '736p', '768p', '1080p', 'custom'):
        raise ValueError('画幅无效')
    margin = data.get('margin', 'normal')
    if margin not in ('tight', 'normal', 'loose'):
        raise ValueError('遮罩边距无效')
    result = {**data, 'mode': kind, 'pictures': pictures, 'resolution': resolution, 'margin': margin,
              'seed': number(data, 'seed', 42, 0, 0xffffffff, True),
              'steps': number(data, 'steps', 6, 1, 100, True),
              'start': number(data, 'start', 0, 0, 7200),
              'length': number(data, 'length', 0, 0, 7200),
              'clip_seconds': number(data, 'clip_seconds', 6, 2.5, 15),
              'motion': number(data, 'motion', 512, 512, 1376, True)}
    if result['motion'] not in (512, 768, 1376):
        raise ValueError('动作参考尺寸无效')
    if resolution == 'custom':
        for name in ('width', 'height'):
            result[name] = number(data, name, 384 if name == 'width' else 256, 256, 2048, True)
            if result[name] % 32:
                raise ValueError('自定义尺寸须为32的倍数')
    for name in ('hat_fix', 'no_lip_sync', 'keep_outline', 'biggest_only'):
        result[name] = data.get(name, name != 'keep_outline')
        if type(result[name]) is not bool:
            raise ValueError(f'{name}须为布尔值')
    result['target'] = str(data.get('target', 'person')).strip()[:100]
    result['change_to'] = str(data.get('change_to', '')).strip()[:600]
    result['edit_mode'] = data.get('edit_mode', 'change')
    result['upscale'] = data.get('upscale', False)
    if type(result['upscale']) is not bool:
        raise ValueError('upscale须为布尔值')
    if kind == 'object':
        if result['edit_mode'] not in ('change', 'remove', 'background', 'add'):
            raise ValueError('局部编辑方式无效')
        if not result['target'] or result['edit_mode'] != 'remove' and not (pictures or result['change_to']):
            raise ValueError('请填写跟踪对象及替换要求，或提供参考图')
        result['paint'] = keyframes(data.get('paint', []), painted=True)
        result['placement'] = keyframes(data.get('placement', []))
        result['action'] = str(data.get('action', '')).strip()[:300]
        if result['paint'] and result['edit_mode'] != 'change' or result['placement'] and result['edit_mode'] != 'add':
            raise ValueError('区域关键帧与编辑方式不匹配')
        if result['edit_mode'] == 'add' and not result['placement']:
            raise ValueError('请先框选新物体的放置区域')
        for point in result['paint'] + result['placement']:
            if result['length'] and point['frame'] >= round(result['length'] * 24):
                raise ValueError('区域关键帧须位于所选视频片段内')
    if kind == 'face' and data.get('face_style', 'mouth') not in ('mouth', 'photo'):
        raise ValueError('人脸修复模式无效')
    return result


def drop_nodes(graph, removed, bypass=None):
    bypass = bypass or {}
    for key in removed:
        graph.pop(key, None)
    for key, node in graph.items():
        for name, value in list(node['inputs'].items()):
            if not link(value) or value[0] not in removed:
                continue
            if value[0] in bypass:
                node['inputs'][name] = bypass[value[0]]
            elif name.startswith(('picture_', 'ref_images.')) or name in ('no_lip_sync', 'faces', 'face_size'):
                del node['inputs'][name]
            else:
                raise ValueError(f'工作流裁剪后仍有悬空引用：{key}.{name}')


def build(data, video, pictures, run_id, root=ROOT_DIR):
    s = normalize(data)
    kind = s['mode']
    graph = json.loads((Path(root) / 'third_party/openjutsu/workflows' / f'{kind}.api.json').read_text(encoding='utf-8'))
    # 与上游loadGraph一致：VHS的无音轨输出不可直接交给H3时间线。
    for video_id in [key for key, n in graph.items() if n['class_type'] == 'VHS_LoadVideo']:
        readers = [(n, name) for n in graph.values() for name, value in n['inputs'].items() if value == [video_id, 2]]
        if readers:
            audio_id = video_id + '_soundtrack'
            for node, name in readers:
                node['inputs'][name] = [audio_id, 0]
            graph[audio_id] = {'class_type': 'H3SoundtrackOrSilence', 'inputs': {'audio': [video_id, 2], 'video_info': [video_id, 3]}}
    # 删除未使用角色以及它们独有的视觉描述分支。
    if kind in ('advanced', 'advanced_maxq'):
        removed = set()
        available = sum(n['class_type'] == 'LoadImage' and re.fullmatch(r'Picture \d', n.get('_meta', {}).get('title', '')) is not None for n in graph.values())
        for k in range(len(pictures) + 1, available + 1):
            load = title(graph, f'Picture {k}')
            removed.update([load, title(graph, f'Describe picture {k}')])
            removed.update(key for key, n in graph.items() if n['class_type'] == 'ImageScaleToMaxDimension' and n['inputs'].get('image') == [load, 0])
        drop_nodes(graph, removed)
    if kind in ('simple', 'advanced', 'advanced_maxq', 'mask') and not s['hat_fix']:
        removed = {key for key, n in graph.items() if re.search(r'\bhats?\b', n.get('_meta', {}).get('title', ''), re.I)}
        bypass = {key: n['inputs']['destination'] for key, n in graph.items() if key in removed and n['class_type'] == 'MaskComposite' and n['inputs'].get('operation') == 'add'}
        drop_nodes(graph, removed, bypass)
    if not s['no_lip_sync']:
        removed, bypass = set(), {}
        for key, n in graph.items():
            name = n.get('_meta', {}).get('title', '')
            if re.fullmatch(r'Mute the (clip|reference) audio H3 hears', name):
                removed.add(key)
                bypass[key] = n['inputs']['audio']
            elif re.fullmatch(r"No lip-sync in the prompt|SAM: faces|SAM 3\.1 track faces|Faces \(shown on the mannequins?\)", name):
                removed.add(key)
        drop_nodes(graph, removed, bypass)
    if kind == 'object':
        plan = graph[title(graph, 'Object Swap Plan (what to change)')]['inputs']
        ref = graph[title(graph, 'Reference Conditioning')]['inputs']
        if not pictures or s['edit_mode'] == 'remove':
            removed = {title(graph, t) for t in ('Picture 1', 'Shrink for the describer', 'Describe picture 1')}
            drop_nodes(graph, removed)
        if s['edit_mode'] in ('remove', 'add') or s['edit_mode'] == 'change' and not s['keep_outline']:
            ref.pop('ref_videos.ref_video_0', None)
            ref.pop('ref_video_audios.ref_video_audio_0', None)
        grow_id = title(graph, 'Grow mask')
        grow = graph[grow_id]['inputs']
        grow['expand'] = {'tight': 10, 'normal': 20, 'loose': 40}[s['margin']]
        if s['edit_mode'] == 'background':
            grow['flip_input'] = True
            grey = graph[title(graph, 'Turn it grey (shape and movement only)')]['inputs']
            grey.update(mask=[grow_id, 0], size=[grow_id, 0])
        for name in ('Tracked area', 'Tracked area, tight (for the grey shape)'):
            graph[title(graph, name)]['inputs']['max_people'] = len([v for v in s['target'].split(',') if v.strip()]) if s['biggest_only'] else 0
        graph[title(graph, 'SAM: what to change')]['inputs']['text'] = s['target']
        plan.update(mode=s['edit_mode'], target=s['target'], change_to=s['change_to'], keep_outline=s['keep_outline'])
        if pictures and s['edit_mode'] != 'remove':
            things = ['place (setting, lighting and surroundings)'] if s['edit_mode'] == 'background' else [s['change_to'] or 'main object'] if s['edit_mode'] == 'add' else [v.strip() for v in s['target'].split(',') if v.strip()]
            words = 30 + 20 * len(things)
            graph[title(graph, 'Describe picture 1')]['inputs'].update(
                prompt=f"Describe the {', '.join(things)} in this picture in about {words} words: shape, colours, materials, patterns and details. Include worn layers outer first. No preamble or unrelated objects.",
                max_length=words * 2 + 40)
        apply_region(graph, s, title, drop_nodes)
    for key, n in graph.items():
        inputs, name, cls = n['inputs'], n.get('_meta', {}).get('title', ''), n['class_type']
        if cls == 'VHS_LoadVideo':
            inputs.update(video=video, skip_first_frames=round(s['start'] * 24), frame_load_cap=round(s['length'] * 24))
        if cls == 'H3FaceTrackCrop' and inputs.get('select') == 'largest':
            inputs['select'] = 'largest_face'
        if cls == 'H3FaceTrackCrop' and os.name != 'nt':
            for field in ('detector', 'fallback_detector'):
                if isinstance(inputs.get(field), str):
                    inputs[field] = inputs[field].replace('\\', '/')
        match = re.fullmatch(r'Picture (\d)', name)
        if cls == 'LoadImage' and match:
            inputs['image'] = pictures[int(match[1]) - 1]
        if cls in ('H3OneClickSwapPlan', 'H3AdvancedSwapPlan', 'H3ObjectSwapPlan'):
            inputs.update(seed=s['seed'], clip_seconds=s['clip_seconds'], steps=s['steps'])
            if kind != 'object':
                roles = [str(p.get('role', '')).replace('\n', ' ').strip()[:200] for p in s['pictures']]
                ordinals = ['', 'second ', 'third ', 'fourth ']
                inputs['roles'] = '\n'.join(role or ('the main person' if len(roles) == 1 else f'the person with the {ordinals[i]}most screen time') for i, role in enumerate(roles)) if any(roles) else ''
            if s['resolution'] == 'custom':
                inputs['short_edge'] = min(s['width'], s['height'])
            else:
                inputs['resolution'] = s['resolution']
        if cls == 'GrowMaskWithBlur' and kind in ('simple', 'advanced', 'advanced_maxq', 'mask'):
            inputs['expand'] = {'tight': 20, 'normal': 40, 'loose': 60}[s['margin']]
        if name == 'SAM: what to replace':
            inputs['text'] = s['target']
        if cls == 'ImageScaleToMaxDimension' and 'motion reference' in name.lower():
            inputs['largest_size'] = s['motion']
        for field, expected in [('model', 'H3 Diffusion Model'), ('describer', 'Describer: Qwen3-VL 8B'), ('text_encoder', 'H3 Text Encoder'), ('video_vae', 'Video VAE'), ('audio_vae', 'Audio VAE'), ('lora', 'DMAD LoRA')]:
            if name == expected:
                input_name = {'model': 'unet_name', 'describer': 'clip_name', 'text_encoder': 'clip_name', 'video_vae': 'vae_name', 'audio_vae': 'vae_name', 'lora': 'lora_name'}[field]
                inputs[input_name] = str(s.get(field, DEFAULTS[field]))
        if cls == 'MiniMaxH3ChainPlanModern':
            # 每次提交使用独立断点目录，禁止拾取不同区间或参数的旧片段。
            inputs['run_name'] = 'workbench_' + hashlib.sha256(run_id.encode()).hexdigest()[:24]
        if cls == 'VHS_VideoCombine':
            inputs['filename_prefix'] = f'openjutsu/{run_id}/result'
        if name == 'Face Fix Chunks':
            inputs['chunk_seconds'] = s['clip_seconds']
        if kind == 'face' and name == 'Seed':
            inputs['noise_seed'] = s['seed']
        if name == 'Schedule':
            inputs['steps'] = s['steps']
    if s['resolution'] == 'custom':
        video_id = next(key for key, n in graph.items() if n['class_type'] == 'VHS_LoadVideo')
        for n in graph.values():
            for name, value in n['inputs'].items():
                if value == [video_id, 0]:
                    n['inputs'][name] = ['custom_size', 0]
        graph['custom_size'] = {'class_type': 'ImageScale', 'inputs': {'image': [video_id, 0], 'upscale_method': 'bilinear', 'width': s['width'], 'height': s['height'], 'crop': 'center'}}
    if kind == 'face' and s.get('face_style', 'mouth') == 'photo':
        del graph[title(graph, 'Blurred face (follow the mouth)')]
        graph[title(graph, 'Face Fix Chunks')]['inputs'].pop('follow_mouth', None)
        graph[title(graph, 'Reference Conditioning')]['inputs'].pop('ref_videos.ref_video_0', None)
    for key, node in graph.items():
        for name, value in node['inputs'].items():
            if link(value) and value[0] not in graph:
                raise ValueError(f'工作流引用不存在：{key}.{name}')
    return graph


def inspect(graph, registry):
    missing_nodes = sorted({node['class_type'] for node in graph.values()} - registry.keys())
    missing_models = []
    for node in graph.values():
        cls = node['class_type']
        if cls not in MODEL_INPUTS or cls not in registry:
            continue
        key, folder = MODEL_INPUTS[cls]
        name = node['inputs'].get(key)
        schema = registry[cls].get('input', {})
        options = (schema.get('required', {}).get(key) or schema.get('optional', {}).get(key) or [[]])[0]
        if isinstance(options, list) and name not in options:
            missing_models.append({'name': name, 'folder': folder})
    return {'ok': not (missing_nodes or missing_models), 'missing_nodes': missing_nodes, 'missing_models': missing_models}
