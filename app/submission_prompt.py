"""旧客户端提交原文时，在生成入口补做助手优化；不对助手正文做质检。"""
from __future__ import annotations

import base64
from io import BytesIO

from PIL import Image, ImageOps

from .assistant_settings import load_assistant_settings
from .config import COMFY_INPUT_DIR
from .prompt_optimizer import is_h3_prompt, load_assistant_providers, optimize_preferred_prompt


def prepare_submission_prompt(payload: dict) -> dict:
    prompt = payload.get('prompt', '')
    if not isinstance(prompt, str):
        raise ValueError('生成提示词必须是文本')
    # 已准备的正文直接提交；不检查其语义、字段或镜头安排。
    if payload.get('assistant_prepared') is True or payload.get('prompt_plan') or is_h3_prompt(prompt):
        return payload
    brief = payload.get('user_brief', '')
    if isinstance(brief, str) and brief.strip() and prompt.strip() != brief.strip():
        return payload
    if not load_assistant_settings()['enabled'] or not load_assistant_providers():
        return payload

    manifest, images = [], []
    root = COMFY_INPUT_DIR.resolve()
    mode = payload.get('mode', 'keyframes')
    references = ([(kind, path, None) for kind, field in (
        ('Picture', 'reference_images'), ('Video', 'reference_videos'), ('Audio', 'reference_audios'))
        for path in payload.get(field, [])] if mode == 'references' else
        [('Picture', payload[role], role) for role in ('first_frame', 'last_frame') if payload.get(role)])
    numbers = {}
    for kind, relative, role in references:
        path = (root / relative).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError('参考素材路径越界') from exc
        if not path.is_file():
            raise ValueError('参考素材文件不存在，请重新选择')
        numbers[kind] = numbers.get(kind, 0) + 1
        tag = f'<{kind} {numbers[kind]}>'
        manifest.append({'tag': tag, 'kind': kind, 'name': path.name, **({'role': role} if role else {})})
        if kind == 'Picture':
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert('RGB')
                image.thumbnail((4096, 4096))
                buffer = BytesIO()
                image.save(buffer, format='JPEG', quality=86)
            images.append({'tag': tag, 'name': path.name,
                           'dataUrl': 'data:image/jpeg;base64,' + base64.b64encode(buffer.getvalue()).decode()})
    request = {'prompt': prompt, 'mode': mode, 'duration': payload.get('duration', 2),
               'assets': '\n'.join(f"{item['tag']} ({item.get('role') or item['kind']})：{item['name']}" for item in manifest),
               'manifest': manifest, 'images': images, 'videoFrames': [], 'text_only': not images}
    # 与正式提交采用同一工作流技巧，兼容旧客户端且不丢失作者规则/固定词库种子。
    from .workflow_center import Center
    request['workflow_id'] = payload.get('workflow_id') or Center().choices()['defaults']['视频']
    request.update({key: payload[key] for key in ('workflow_skill_id', 'workflow_skill_sha256', 'seed') if key in payload})
    try:
        result = optimize_preferred_prompt(request)
    except (ValueError, RuntimeError, TimeoutError, OSError) as exc:
        raise ValueError(f'云端助手优化失败，未提交生成：{exc}') from exc
    optimizer = result.get('optimizer', {})
    if optimizer.get('source') != 'assistant':
        reason = str(optimizer.get('warning') or '助手没有返回优化结果').replace('，已使用原始提示词', '')
        raise ValueError(f'云端助手优化失败，未提交生成：{reason}')
    return {**payload, 'prompt': result['prompt'], 'user_brief': brief or prompt,
            'prompt_plan': {**result.get('plan', {}), 'assistant_submission': {
                'source': 'assistant', 'model': optimizer.get('model'), 'stages': optimizer.get('stages', []),
                'prepared_at': 'generation_entry', 'quality_check': False}}}
