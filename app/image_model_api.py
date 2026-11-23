"""OpenAI 图片模型目录：家族别名、具体工作流和调用级采样参数。"""
from __future__ import annotations

import copy

from .workflow_center import Center, FAMILIES
from .workflow_recipes import SAMPLERS, SCHEDULERS, normalize_advanced
from .qwen_workflow import MODEL, LEGACY_MODEL

PREFIX = 'workflow:'
ALIASES = {'qwen21': 'Qwen2.1', 'qwenimg': 'Qwen2.1', 'qwen-image-2.1': 'Qwen2.1',
           'krea2': 'Krea2', 'krea-2': 'Krea2', 'krea-2-turbo': 'Krea2', 'krea2-turbo': 'Krea2',
           'zimage': 'ZImage', 'moss': 'MOSS', 'minimax-image': 'MiniMaxImage', 'minimax-h3-image': 'MiniMaxImage', 'minimaximg': 'MiniMaxImage'}


def reference_limits(workflow):
    family = workflow['family']
    maximum = workflow.get('max_references')
    if maximum is None:
        maximum = {'Qwen2.1': 20, 'Krea2': 3, 'ZImage': 1, 'MOSS': 0, 'MiniMaxImage': 16}.get(family, 0)
    if family == 'Krea2' and not workflow.get('recipe') and not workflow.get('style'):
        maximum = 0  # 基础文生图组合没有风格 LoRA，不能宣称可直接接收参考图。
    return workflow.get('min_references') or 0, maximum


def parameter_schema(workflow):
    recipe = workflow.get('recipe')
    stages = ['main', 'secondary'] if recipe == 'moss-hd' else ['main', 'secondary', 'upscale'] if recipe else ['main']
    advanced = {}
    for stage in stages:
        fields = {'cfg': {'type': 'number', 'minimum': 0, 'maximum': 30},
                  'sampler_name': {'type': 'string', 'enum': list(SAMPLERS)},
                  'scheduler': {'type': 'string', 'enum': list(SCHEDULERS)}}
        if not recipe or stage == 'upscale' or stage == 'secondary' and recipe in {'krea', 'krea-v5'}:
            fields['denoise'] = {'type': 'number', 'minimum': 0, 'maximum': 1}
        if stage != 'main':
            fields['steps'] = {'type': 'integer', 'minimum': 1, 'maximum': 80}
        if recipe and (stage == 'main' or stage == 'secondary' and recipe not in {'krea', 'krea-v5'}):
            fields.update({key: {'type': 'integer', 'minimum': 0 if key == 'start_at_step' else 1, 'maximum': 80}
                           for key in ('start_at_step', 'end_at_step')})
        advanced[stage] = {'type': 'object', 'additionalProperties': False, 'properties': fields}
    result = {'size': {'type': 'string', 'default': '1024x1024', 'description': '宽x高，遵循图片服务尺寸边界'},
              'steps': {'type': 'integer', 'minimum': 4 if recipe else 1, 'maximum': 80, 'default': workflow['steps']},
              'seed': {'type': 'integer', 'minimum': 0, 'maximum': 2**63 - 1},
              'n': {'type': 'integer', 'minimum': 1, 'maximum': 8, 'default': 1},
              'cfg': {**advanced['main']['properties']['cfg'], 'default': workflow['cfg']},
              'sampler_name': advanced['main']['properties']['sampler_name'],
              'scheduler': advanced['main']['properties']['scheduler'],
              'transparent': {'type': 'boolean', 'default': False},
              'optimize_prompt': {'type': 'boolean', 'default': False},
              'advanced': {'type': 'object', 'additionalProperties': False, 'properties': advanced}}
    if 'denoise' in advanced['main']['properties']:
        result['denoise'] = advanced['main']['properties']['denoise']
    if workflow.get('family') == 'MiniMaxImage':
        result['steps'].update(minimum=6, maximum=6, default=6)
        result['cfg'].update(minimum=1, maximum=1, default=1)
    return result


def workflow_models(root):
    center = Center(root)
    data = center.load()
    resources = center.resources(data)
    items = []
    for workflow in center.workflows(data, resources):
        if workflow.get('type') != '图片' or workflow.get('family') not in FAMILIES:
            continue
        minimum, maximum = reference_limits(workflow)
        style = resources.get('krea-style', {})
        if workflow['family'] == 'Krea2' and workflow.get('recipe') and not workflow.get('style') and not (style.get('ready') or style.get('downloadable')):
            maximum = 0
        # 只公布能力与资源名称，不泄漏权重路径、提示词文件或节点配置。
        missing = [resources.get(key, {}).get('name', key) for key in workflow.get('missing', [])]
        metadata = {'protocol': 'openai_images', 'workflow_id': workflow['id'],
                    'family': workflow['family'], 'ready': bool(workflow.get('ready')),
                    'supported': bool(workflow.get('supported')), 'missing_resources': missing,
                    'default': data['defaults'].get('图片') == workflow['id'],
                    'min_request_references': minimum, 'max_request_references': maximum,
                    'input_modalities': ['text', 'image'] if maximum else ['text'],
                    'output_modalities': ['image'], 'transparent_background': True,
                    'mask': workflow['family'] == 'Qwen2.1' and not workflow.get('recipe'),
                    'reference_mode': 'style' if workflow['family'] == 'Krea2' else 'edit',
                    'parameters': parameter_schema(workflow)}
        items.append({'id': PREFIX + workflow['id'], 'object': 'model', 'created': 0,
                      'owned_by': 'local', 'type': 'image', 'display_name': workflow['name'],
                      'metadata': metadata})
    return items


def resolve_workflow(request, root, reference_count):
    """显式 ID 精确匹配；家族别名优先同族默认，再选择就绪组合。"""
    center = Center(root)
    model = str(request.model or '')
    explicit_minimax = request.workflow_id or request.extra_body.get('workflow_id') or model
    if explicit_minimax.removeprefix(PREFIX) == 'minimax-image-default' or (ALIASES.get(model.lower()) == 'MiniMaxImage' and not request.workflow_id and not request.extra_body.get('workflow_id')):
        center.check_family('MiniMaxImage')
        preset = next((w for w in center.workflows() if w['id'] == 'minimax-image-default'), None)
        if preset and not preset.get('ready'):
            if reference_count > 16:raise ValueError('MiniMax Image支持最多16张参考图')
            return {'id':preset['id'],'name':preset['name'],'family':'minimax-image','settings':{},'steps':6,'cfg':1}

    explicit = request.workflow_id or request.extra_body.get('workflow_id')
    mode = 'references' if reference_count else 'text'
    if explicit:
        explicit = explicit.removeprefix(PREFIX)
        if model.startswith(PREFIX) and model != PREFIX + explicit:
            raise ValueError('model 与 workflow_id 指向不同工作流')
        return center.resolve(explicit, '图片', mode=mode, prepare_missing=True)
    if model.startswith(PREFIX):
        return center.resolve(model[len(PREFIX):], '图片', mode=mode, prepare_missing=True)
    data = center.load()
    workflows = center.workflows(data)
    exact = next((w for w in workflows if w['id'] == model), None)
    if exact:
        return center.resolve(exact['id'], '图片', mode=mode, prepare_missing=True)
    family = ALIASES.get(model.lower())
    if model in {MODEL, LEGACY_MODEL, 'qwen-image-2.1-uncensored'}:
        family = 'Qwen2.1'
    if family:
        matches = [w for w in workflows if w.get('type') == '图片' and w.get('family') == family and w.get('supported')]
        suitable = [w for w in matches if w.get('ready') and reference_limits(w)[0] <= reference_count <= reference_limits(w)[1]]
        suitable.sort(key=lambda w: w['id'] != data['defaults'].get('图片'))
        if suitable:
            return center.resolve(suitable[0]['id'], '图片', mode=mode, prepare_missing=True)
        if matches:
            # 不回落到旧的空模型配置，也不跨家族偷偷替换。
            if any(w.get('ready') for w in matches):
                raise ValueError('所选模型家族没有支持当前参考图数量的就绪工作流')
            return center.resolve(matches[0]['id'], '图片', mode=mode, prepare_missing=True)
    if 'model' in request.model_fields_set:
        # 没有工作流中心配置的旧客户端继续使用原有模型映射及错误校验。
        return None
    return center.resolve(None, '图片', mode=mode, prepare_missing=True)


def sampling_settings(request, workflow, settings, steps):
    settings = copy.deepcopy(settings)
    advanced = copy.deepcopy(request.extra_body.get('advanced', {}))
    if request.advanced:
        advanced = copy.deepcopy(request.advanced)
    if not isinstance(advanced, dict):
        raise ValueError('advanced 必须为对象')
    incoming = {key: getattr(request, key) if getattr(request, key) is not None else request.extra_body.get(key)
                for key in ('cfg', 'sampler_name', 'scheduler', 'denoise')}
    main = {key: value for key, value in incoming.items() if value is not None}
    if main:
        advanced['main'] = {**advanced.get('main', {}), **main}
    # 与工作流已保存的设置合并；本次请求优先且永不写回中心配置。
    merged = copy.deepcopy(settings.get('advanced', {}))
    for stage, values in advanced.items():
        if not isinstance(values, dict):
            raise ValueError('高级采样阶段必须为对象')
        merged[stage] = {**merged.get(stage, {}), **values}
    family = next((name for name, code in FAMILIES.items() if code == (workflow or {}).get('family')), '')
    normalized = normalize_advanced(merged, family=family, recipe=settings.get('recipe'), steps=steps)
    if normalized or 'advanced' in settings:
        settings['advanced'] = normalized
    cfg = normalized.get('main', {}).get('cfg')
    if cfg is not None:
        settings['workflow_cfg'] = cfg
        if workflow:
            workflow['cfg'] = cfg
    return settings
