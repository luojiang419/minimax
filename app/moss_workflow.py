"""作者 Moody MOSS 25 步工作流；正向文本由配套技巧编译后直接进入 MOSS 编码器。"""
from __future__ import annotations

import json
from pathlib import Path

from .external_models import alias_path


def build(root, settings, prompt, width, height, steps, seed, references):
    if references:
        raise ValueError('MOSS 文生图工作流不接收图像编辑素材')
    hd = settings.get('recipe') == 'moss-hd'
    graph = json.loads((Path(root) / 'app/workflow_templates' / ('moss-hd.json' if hd else 'moss.json')).read_text(encoding='utf-8'))
    components = settings['components']
    for key, role, category, field in [('761', 'model', 'diffusion_models', 'unet_name'),
                                     ('755', 'clip', 'text_encoders', 'clip_name'), ('757', 'vae', 'vae', 'vae_name')]:
        path = components.get(role)
        if not path or not Path(path).is_file():
            raise ValueError('MOSS 组件缺失：' + role)
        graph[key]['inputs'][field] = alias_path(category, path, root)
    graph['627']['inputs']['text'] = prompt
    # Layout 自带文字时，不沿用作者摄影负向词中的 text / logo，避免压制用户指定标题。
    if prompt.lstrip().startswith('{'):
        graph['859' if hd else '864']['inputs']['text'] = 'worst quality, low quality, blurry, jpeg artifacts, watermark'
    graph['698']['inputs'].update(width=width, height=height)
    sampler = graph['599']['inputs']
    sampler.update(noise_seed=seed, steps=steps, end_at_step=max(1, round(steps*12/16)) if hd else steps, cfg=settings.get('workflow_cfg', 3))
    sampler.update(settings.get('advanced', {}).get('main', {}))
    if hd:
        secondary = graph['858']['inputs']
        secondary.update(noise_seed=seed+1, cfg=settings.get('workflow_cfg', 3))
        secondary.update(settings.get('advanced', {}).get('secondary', {}))
        paths = settings.get('recipe_resources', {})
        for ident in ('seed7mixed', 'seed-vae', 'clear-soft'):
            if not paths.get(ident) or not Path(paths[ident]).is_file():
                raise ValueError('MOSS 高清流程缺少配套模型：' + ident)
        graph['714']['inputs'].update(model=Path(paths['seed7mixed']).name, attention_mode='sdpa', blocks_to_swap=36)
        graph['710']['inputs']['model'] = Path(paths['seed-vae']).name
        graph['864']['inputs']['model_name'] = alias_path('upscale_models', paths['clear-soft'], root)
        output = settings.get('moss_output_size', {'width': width, 'height': height})
        graph['713']['inputs'].update(resolution=max(768, min(output.values())), max_resolution=max(768, max(output.values())), seed=seed+2)
        # 原图的前端 LoRA 空容器、种子算术及预览桥均展开为等价 API 输入。
        bypass = {'855': graph['855']['inputs']['model'], '735': graph['735']['inputs']['images']}
        for node in graph.values():
            for key, value in list(node['inputs'].items()):
                if isinstance(value, list) and len(value) == 2 and str(value[0]) in bypass:
                    node['inputs'][key] = bypass[str(value[0])]
        for ident in ('855', '735', '771', '773'):
            graph.pop(ident, None)
    if settings.get('loras'):
        link = ['761', 0]
        for index, item in enumerate(settings['loras']):
            key = 'moss_lora_' + str(index)
            graph[key] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {
                'model': link, 'lora_name': alias_path('loras', item['path'], root), 'strength_model': item['strength']}}
            link = [key, 0]
        sampler['model'] = link
        if hd:
            graph['858']['inputs']['model'] = link
    graph['8'] = graph.pop('732')
    graph['8']['inputs']['filename_prefix'] = 'Workbench/MoodyMOSS'
    return graph
