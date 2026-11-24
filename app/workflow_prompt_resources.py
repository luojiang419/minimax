"""工作流配套技巧：原文件校验、绑定及实际编码器输出契约。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = Path('app/workflow_resources')


def catalog(root=ROOT):
    path = Path(root) / DIRECTORY / 'manifest.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}


def skill_id(workflow, model=None):
    if 'prompt_skill' in workflow:
        return workflow['prompt_skill'] or ''
    # 升级前另存的 Moody Krea 组合也保留配套规则，无需改写用户配置。
    if workflow.get('recipe') in {'krea', 'krea-v5'}:
        return 'skill-krea'
    name = ' '.join(str(value or '') for value in [workflow.get('name'), (model or {}).get('name'), (model or {}).get('filename')]).lower()
    if workflow.get('family') == 'Krea2' and 'moody' in name:
        return 'skill-krea'
    if workflow.get('family') == 'H3' and any(row.get('id') in {'mystic-fl', 'mystic-ref'} for row in workflow.get('loras', [])):
        return 'skill-h3'
    return ''


def profile(workflow, root=ROOT, *, include_text=False):
    id = skill_id(workflow)
    if not id:
        return None
    entry = catalog(root).get(id)
    if not entry or workflow.get('family') not in entry['families']:
        raise ValueError('提示词技巧与工作流架构不兼容')
    path = Path(root) / DIRECTORY / entry['filename']
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise ValueError('工作流配套提示词技巧缺失，请修复应用资源：' + entry['name']) from error
    if hashlib.sha256(raw).hexdigest() != entry['sha256']:
        raise ValueError('工作流配套提示词技巧校验失败：' + entry['name'])
    result = {key: entry[key] for key in ('name', 'sha256', 'version', 'source_url')}
    result.update(id=id, workflow_id=workflow.get('id'), encoder=workflow.get('encoder'), adapter_version='workflow-encoder-v1')
    if include_text:
        result['text'] = raw.decode('utf-8-sig')
    return result


def for_request(request, kind='视频', root=ROOT):
    """以工作流身份解析技巧，不接受客户端任意文件路径或指南正文。"""
    from . import adult_video_access
    from .workflow_center import Center, restricted_workflow
    center = Center(root)
    data = center.load()
    id = request.get('workflow_id', request.get('workflowId'))
    if not id or id == '__legacy__':
        return None
    workflow = next((w for w in center.saved_workflows(data) if w['id'] == id), None)
    if not workflow or workflow['type'] != kind:
        raise ValueError('提示词优化的工作流不存在或类型不符')
    if not adult_video_access.unlocked() and restricted_workflow(workflow, data['resources']):
        raise ValueError(adult_video_access.LOCKED_MESSAGE)
    if 'prompt_skill' not in workflow:
        workflow = {**workflow, 'prompt_skill': skill_id(workflow, center.resources(data).get(workflow.get('main')))}
    result = profile(workflow, root, include_text=True)
    expected = request.get('workflow_skill_id', request.get('workflowSkillId'))
    if expected is not None and expected != (result or {}).get('id', ''):
        raise ValueError('工作流提示词技巧已变化，请刷新后重试')
    expected_sha = request.get('workflow_skill_sha256', request.get('workflowSkillSha256'))
    if expected_sha and expected_sha != (result or {}).get('sha256'):
        raise ValueError('工作流提示词技巧版本已变化，请刷新后重试')
    return result


def h3_rules(resource, mode):
    contract = (
        '输出六段且依次为 subject_definitions, summary, retention_analysis, detailed_description, overall_soundscape, non_diegetic_music。'
        if mode == 'references' else
        '本次是 H3 基础/首尾帧编码器，作者指南的六段仅用于内部理解；最终只输出 integrated_multimodal_description, overall_soundscape, non_diegetic_music 三段。'
        '无素材直接从 integrated_multimodal_description: 开始；首帧用 For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.；'
        '有尾帧用 How the reference pictures align with the target video — 声明真实 Picture 对齐 0.00-second mark 或目标时长 S.SS-second mark。'
        '不得向基础编码器输出 subject_definitions/summary/retention_analysis/detailed_description。'
    )
    return (resource['text'] + '\n\n工作台编码器适配契约（优先于原资源的输出格式示例）：\n' + contract +
            '\n每段使用字段名加冒号；[Shot 1] 不带时间戳，真实切镜才用 [Shot N] At MM:SS.mmm。'
            '用户明确要求优先，保留用户语言的对白和文字；只引用真实素材。保留作者的连续性、空间、人物、镜头和声音细节规则。')


def resource_content(id, root=ROOT):
    """仅导出随应用校验的资源，拒绝客户端提供路径。"""
    from . import adult_video_access

    if id in adult_video_access.RESOURCE_IDS and not adult_video_access.unlocked():
        raise ValueError(adult_video_access.LOCKED_MESSAGE)
    manifest = catalog(root)
    if id in manifest:
        entry = manifest[id]
        folder = Path(root) / DIRECTORY
    else:
        folder = Path(root) / DIRECTORY / 'originals'
        manifest_path = folder / 'manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if id not in manifest:
            raise ValueError('没有此配套原始资源')
        entry = manifest[id]
    path = folder / entry['filename']
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry['sha256']:
        raise ValueError('配套原始资源校验失败')
    return {'id': id, **entry, 'text': raw.decode('utf-8-sig')}


def prepare_moss_prompt(request, root=ROOT):
    """执行 Moss 自带 Caption/Layout 编译；不向其他架构冒充已接入 Moss 推理。"""
    from .prompt_optimizer import load_assistant_providers, _decrypt_assistant_key, _provider_completion
    from .assistant_settings import load_assistant_settings
    prompt = request.get('prompt', '')
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 10000:
        raise ValueError('请输入有效的 MOSS 图片需求')
    width, height = request.get('width', 1024), request.get('height', 1024)
    if any(isinstance(v, bool) or not isinstance(v, int) or not 256 <= v <= 4096 or v % 16 for v in (width, height)):
        raise ValueError('MOSS 画布须为 256～4096 范围内的 16 倍数')
    resource = profile({'id': 'moss-prompt', 'family': 'MOSS', 'prompt_skill': 'skill-moss'}, root, include_text=True)
    if not load_assistant_settings()['enabled']:
        raise ValueError('请启用 AI 助手后使用配套技巧')
    providers = load_assistant_providers()
    failures = []
    for provider in providers:
        key = ''
        try:
            key = _decrypt_assistant_key(provider['encryptedKey'])
            complete = _provider_completion(provider, key)
            text = complete('moody-moss-compile', {'messages': [
                {'role': 'system', 'content': resource['text']},
                {'role': 'user', 'content': json.dumps({'canvas': {'width': width, 'height': height}, 'request': prompt}, ensure_ascii=False)}]}, False).strip()
            if text.startswith('{'):
                layout = json.loads(text)
                if layout.get('bbox_coord_space') != 'abs_centralized' or layout.get('bbox_format') != 'yxyx':
                    raise ValueError('MOSS Layout 未编译为 abs_centralized/yxyx 格式')
                if not isinstance(layout.get('summary'), dict) or not isinstance(layout.get('items'), list):
                    raise ValueError('MOSS Layout 缺少 summary/items')
                for item in layout['items']:
                    box = item.get('bbox', [])
                    if len(box) != 4 or any(isinstance(v, bool) or not isinstance(v, int) for v in box) or box[0] >= box[2] or box[1] >= box[3]:
                        raise ValueError('MOSS Layout 坐标无效')
                    if not (-height//2 <= box[0] < box[2] <= height//2 and -width//2 <= box[1] < box[3] <= width//2):
                        raise ValueError('MOSS Layout 坐标超出当前画布')
                text = json.dumps(layout, ensure_ascii=False, separators=(',', ':'))
            if not text or len(text) > 16000:
                raise ValueError('MOSS 编译结果为空或过长')
            return {'prompt': text, 'optimizer': {'source': 'assistant', 'name': provider['name'],
                    'model': provider['defaultModel'], 'workflow_prompt': {k: v for k, v in resource.items() if k != 'text'}}}
        except Exception as error:
            failures.append(provider['name'] + '：' + str(error).replace(key, '[已隐藏]') if key else provider['name'] + '：请求失败')
    raise ValueError('MOSS 配套技巧执行失败：' + '；'.join(failures) if failures else '请先配置 AI 助手')
