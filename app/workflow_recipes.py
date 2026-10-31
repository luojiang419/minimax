"""把已实测的多阶段图绑定到工作台组件与任务输入；模板不携带权重。"""
from __future__ import annotations

import copy
import json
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


def specification(name):
    if name not in RECIPES:
        raise ValueError('不支持的多阶段工作流')
    return RECIPES[name]


def build(root, settings, prompt, width, height, steps, seed, references):
    spec = specification(settings['recipe'])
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
