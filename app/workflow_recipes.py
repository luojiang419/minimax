"""把已实测的多阶段图绑定到工作台组件与任务输入；模板不携带权重。"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from .external_models import alias_path

RECIPES = {
    'krea': {'family': 'Krea2', 'template': 'krea', 'model': '761', 'clip': '755', 'vae': '757', 'prompt': '627',
             'seed': '649', 'latent': '698', 'sampler': '599', 'output': '732',
             'upscale': ('644', 'extra-0-4x-clearrealityv1'), 'min_references': 0, 'max_references': 0},
    'zit-i2i': {'family': 'ZImage', 'template': 'zit-i2i', 'model': '46', 'clip': '39', 'vae': '40', 'prompt': '500',
                'seed': '454', 'image': '492', 'resize': '491', 'sampler': '483', 'output': '471',
                'upscale': ('171', 'upscale-ultrasharp'), 'min_references': 1, 'max_references': 1},
    'zib-zit': {'family': 'ZImage', 'template': 'zib-zit', 'model': '673', 'base': '668', 'clip': '634', 'vae': '641', 'prompt': '627',
                'seed': '649', 'latent': '698', 'sampler': '599', 'output': '732',
                'upscale': ('644', 'upscale-nomos'), 'min_references': 0, 'max_references': 0},
}

SAMPLERS = ('euler', 'euler_ancestral', 'dpmpp_2m', 'dpmpp_2m_sde', 'res_multistep')
SCHEDULERS = ('simple', 'beta', 'sgm_uniform', 'normal', 'karras', 'exponential')


def normalize_advanced(value, *, family, recipe=None, default_h3=False, steps=20):
    """只接受实际链路存在的阶段；空字段沿用原模板及比例。"""
    if not isinstance(value, dict):
        raise ValueError('高级采样设置必须为对象')
    if default_h3 and value:
        raise ValueError('默认 H3 工作流不支持高级采样设置')
    stages = {'main', 'secondary', 'upscale'} if recipe else {'main'}
    result = {}
    for stage, fields in value.items():
        if stage not in stages or not isinstance(fields, dict):
            raise ValueError('此工作流不存在对应的高级采样阶段')
        allowed = {'sampler_name', 'scheduler'}
        if not recipe or stage == 'upscale' or stage == 'secondary' and recipe == 'krea':
            allowed.add('denoise')
        if family != 'H3':
            allowed.add('cfg')
        if stage != 'main':
            allowed.add('steps')
        if recipe and (stage == 'main' or stage == 'secondary' and recipe != 'krea'):
            allowed.update(('start_at_step', 'end_at_step'))
        clean = {}
        for key, raw in fields.items():
            if key not in allowed:
                raise ValueError('不支持的高级采样参数：' + key)
            if raw is None or raw == '':
                continue
            if key in {'sampler_name', 'scheduler'}:
                choices = SAMPLERS if key == 'sampler_name' else SCHEDULERS
                if family == 'H3' and key == 'sampler_name':
                    choices = ('euler', 'res_multistep')
                if raw not in choices:
                    raise ValueError('不支持的采样器或调度器')
                clean[key] = raw
                continue
            if isinstance(raw, bool):
                raise ValueError('高级采样参数必须为数值')
            try:
                number = float(raw)
            except (ValueError, TypeError, OverflowError) as error:
                raise ValueError('高级采样参数必须为有限数值') from error
            maximum = 80 if key in {'steps', 'start_at_step', 'end_at_step'} else 30 if key == 'cfg' else 1
            minimum = 1 if key in {'steps', 'end_at_step'} else 0
            integer = key in {'steps', 'start_at_step', 'end_at_step'}
            if not math.isfinite(number) or not minimum <= number <= maximum or integer and not number.is_integer():
                raise ValueError('高级采样参数超出范围：' + key)
            clean[key] = int(number) if integer else number
        auto_steps = (max(1, round(steps / 2)) if recipe == 'krea' else
                      max(2, round(steps * 11 / 17)) if recipe == 'zib-zit' else steps)
        count = clean.get('steps', auto_steps if stage == 'secondary' else 4 if stage == 'upscale' else steps)
        default_start, default_end = 0, count
        if stage == 'main' and recipe == 'zit-i2i':
            default_start, default_end = round(steps * 5 / 9), round(steps * 7 / 9)
        elif stage == 'main' and recipe == 'zib-zit':
            default_end = max(1, round(steps * 12 / 17))
        elif stage == 'secondary' and recipe in {'zit-i2i', 'zib-zit'}:
            original_start = round(steps * (4 / 9 if recipe == 'zit-i2i' else 5 / 17))
            default_start = min(count - 1, round(original_start * count / auto_steps))
        start = clean.get('start_at_step', default_start)
        end = clean.get('end_at_step', default_end)
        if start >= end or end > count:
            raise ValueError('采样起止步数须满足 0 ≤ 起始 < 结束 ≤ 总步数')
        if clean:
            result[stage] = clean
    return result


def apply_single_sampling(graph, family, settings):
    main = settings.get('advanced', {}).get('main', {})
    for node in graph.values():
        kind, inputs = node.get('class_type'), node.get('inputs', {})
        if family == 'h3':
            if kind == 'KSamplerSelect' and 'sampler_name' in main:
                inputs['sampler_name'] = main['sampler_name']
            if 'scheduler' in inputs and 'steps' in inputs:
                inputs.update({k: v for k, v in main.items() if k in {'scheduler', 'denoise'}})
        elif kind == 'KSampler':
            inputs.update(main)
    return graph


def specification(name):
    if name not in RECIPES:
        raise ValueError('不支持的多阶段工作流')
    return RECIPES[name]


def build(root, settings, prompt, width, height, steps, seed, references):
    spec = specification(settings['recipe'])
    # 准备阶段使用 1 步探测组件，不应在此重新校验用户步数。
    graph = json.loads((Path(root) / 'app/workflow_templates' / (spec['template'] + '.json')).read_text(encoding='utf-8'))
    components = settings['components']
    for key, role, category, field in [('model', 'model', 'diffusion_models', 'unet_name'),
                                     ('base', 'base_model', 'diffusion_models', 'unet_name'),
                                     ('clip', 'clip', 'text_encoders', 'clip_name'), ('vae', 'vae', 'vae', 'vae_name')]:
        if key not in spec:
            continue
        path = components.get(role)
        if not path or not Path(path).is_file():
            raise ValueError('多阶段工作流组件已丢失：' + role)
        node = graph[spec[key]]
        node['inputs'][field] = alias_path(category, path, root)
        if key in {'model', 'base'}:
            if path.lower().endswith('.gguf'):
                node['class_type'] = 'UnetLoaderGGUF'; node['inputs'].pop('weight_dtype', None)
            else:
                node['class_type'] = 'UNETLoader'; node['inputs']['weight_dtype'] = 'default'
    upscale_node, resource = spec['upscale']
    path = settings.get('recipe_resources', {}).get(resource)
    if not path or not Path(path).is_file():
        raise ValueError('多阶段工作流缺少放大模型：' + resource)
    graph[upscale_node]['inputs']['model_name'] = alias_path('upscale_models', path, root)
    prompt_field = 'value' if graph[spec['prompt']]['class_type'] == 'PrimitiveStringMultiline' else 'text'
    graph[spec['prompt']]['inputs'][prompt_field] = prompt
    graph[spec['seed']]['inputs']['seed'] = seed
    sampler = graph[spec['sampler']]['inputs']
    sampler.update(steps=steps, cfg=settings.get('workflow_cfg', 1))
    if 'latent' in spec:
        latent = graph[spec['latent']]['inputs']
        latent.update(width=width, height=height)
        if settings['recipe'] == 'krea':
            graph.pop('850', None)  # 尺寸来自任务画幅，替换原固定分辨率选择器。
    if 'image' in spec:
        directory = settings.get('recipe_resources', {}).get('florence-promptgen')
        if not directory or not Path(directory).is_dir():
            raise ValueError('缺少已登记的 Florence 自动描述模型目录')
        graph['495'] = {'class_type': 'MiniMaxLocalFlorence2', 'inputs': {
            'model_directory': alias_path('llm_directories', directory, root), 'precision': 'fp16'}}
        graph[spec['image']]['inputs']['image'] = references[0] if references else 'workbench-reference-probe.png'
        graph[spec['resize']]['inputs'].update(width=width, height=height)
        for key, start, end in [('483', 5 / 9, 7 / 9), ('484', 4 / 9, None)]:
            graph[key]['inputs'].update(steps=steps, cfg=settings.get('workflow_cfg', 1), start_at_step=max(0, round(steps * start)),
                                        end_at_step=round(steps * end) if end is not None else 999)
    elif settings['recipe'] == 'krea':
        sampler['end_at_step'] = steps
        graph['842']['inputs'].update(steps=max(1, round(steps / 2)), cfg=settings.get('workflow_cfg', 1))
    else:
        sampler['end_at_step'] = max(1, round(steps * 12 / 17))
        graph['638']['inputs'].update(steps=max(2, round(steps * 11 / 17)), noise_seed=seed + 1,
                                       start_at_step=max(0, round(steps * 5 / 17)))
        graph['695']['inputs']['seed'] = seed + 2
        graph['635']['inputs']['value'] = prompt
    for node in graph.values():
        if node['class_type'] == 'UltimateSDUpscale':
            node['inputs']['seed'] = seed + 2
            # 保持分块处理，避免用户选大画幅时一次解码整个画面。
            node['inputs'].update(tile_width=768, tile_height=768, batch_size=1)
    advanced = settings.get('advanced', {})
    # 起止步数随各自阶段的总步数缩放，显式设置优先于自动比例。
    for stage, key in [('main', spec['sampler']),
                       ('secondary', '842' if settings['recipe'] == 'krea' else '484' if settings['recipe'] == 'zit-i2i' else '638')]:
        inputs = graph[key]['inputs']
        custom = advanced.get(stage, {})
        original_steps = inputs['steps']
        count = custom.get('steps', original_steps)
        if count != original_steps:
            for field in ('start_at_step', 'end_at_step'):
                if field in inputs and inputs[field] <= original_steps:
                    inputs[field] = round(inputs[field] * count / original_steps)
        # KSamplerAdvanced 使用起止步数控制噪声范围，不接受 denoise 输入。
        inputs.update({k: v for k, v in custom.items() if k != 'denoise' or 'denoise' in inputs})
        if 'start_at_step' in inputs:
            end = min(inputs['end_at_step'], inputs['steps'])
            inputs['start_at_step'] = max(0, min(inputs['start_at_step'], end - 1))
    for node in graph.values():
        if node['class_type'] == 'UltimateSDUpscale':
            node['inputs'].update(advanced.get('upscale', {}))
    # 只把用户选中的 LoRA 加到主模型；ZIB 的 Base 模型保持独立。
    base = spec['model']; link = [base, 0]; additions = {}
    for index, item in enumerate(settings.get('loras', [])):
        key = f'workbench_lora_{index}'
        additions[key] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {
            'model': link, 'lora_name': alias_path('loras', item['path'], root), 'strength_model': item['strength']}}
        link = [key, 0]
    if additions:
        for node in graph.values():
            for field, value in node['inputs'].items():
                if value == [base, 0]:
                    node['inputs'][field] = link
        graph.update(additions)
    final = copy.deepcopy(graph[spec['output']]['inputs']['images'])
    for key in list(graph):
        if graph[key]['class_type'] == 'SaveImage':
            del graph[key]
    graph['8'] = {'class_type': 'SaveImage', 'inputs': {'images': final, 'filename_prefix': 'Workbench/' + settings['recipe']}}
    # rgthree 的交互种子节点只接受 2^50；工作台允许更大的整数种子。
    # API 图直接绑定其输出值，保留用户种子及分阶段偏移，不截断或取模。
    seeds = {key: node['inputs']['seed'] for key, node in graph.items()
             if node['class_type'] == 'Seed (rgthree)'}
    for node in graph.values():
        for field, value in node['inputs'].items():
            if (isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)
                    and value[0] in seeds and value[1] == 0):
                node['inputs'][field] = seeds[value[0]]
    for key in seeds:
        del graph[key]
    return graph
