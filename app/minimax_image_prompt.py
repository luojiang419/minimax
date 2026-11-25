"""MiniMax 官方图片提示词模板和工作台的消息适配。"""
import io
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image

REVISION = '35603d4b63949afa12cb098227fffefedf081afa'
DIRECTORY = Path(__file__).resolve().parent / 'workflow_resources/minimax-image-pe/prompt'
REFERENCE = re.compile(r'<Picture\s*(\d+)>|<image(\d+)>|参考图\s*(\d+)', re.IGNORECASE)


@lru_cache(maxsize=3)
def _template(name):
    return (DIRECTORY / name).read_text(encoding='utf-8')


def _tags(text):
    return REFERENCE.sub(
        lambda match: f'<Picture {int(next(value for value in match.groups() if value))}>', text,
    )


def reference_ratios(images):
    ratios = []
    for raw in images:
        with Image.open(io.BytesIO(raw)) as image:
            width, height = image.size
            divisor = math.gcd(width, height)
            ratios.append(f'{width // divisor}:{height // divisor}')
    return ratios


def messages(context, thumbnails, reference_ratios, vision, repair):
    system = (
        'The user instruction describes the desired image. Follow the supplied MiniMax template. '
        'Preserve explicitly specified subjects, counts and exact visible text. '
        'Do not introduce text, brands or watermarks unless requested. Return only the required JSON object.'
    )
    system += f' The workbench canvas is {context["wh_ratio"]}. Keep the caption compatible with that shape.'
    if context['transparent']:
        system += ' The selected output is transparent. Describe the isolated subject with no scenery.'
    if repair:
        system += f' Correct the previous result: {repair}'
    prompt = context['raw_prompt']
    if not thumbnails:
        task = _template('t2i/task_prompt.txt')
        before, after = task.rsplit('input_text: {}', 1)
        content = before + 'input_text: ' + prompt + after
        system = _template('t2i/system_prompt.txt') + '\n\n' + system
    else:
        if not vision:
            system += (
                ' Image pixels are unavailable. Rewrite the stated edits using their reference labels. '
                'Do not infer visual details that the user did not specify.'
            )
        count = len(thumbnails)
        content = [
            {'type': 'text', 'text': _template('edit/task_prompt.txt')},
            {'type': 'text', 'text': f'Reference Image Count:\n{count} input image(s), labeled <Picture 1> through <Picture {count}>.'},
        ]
        for index, (url, ratio) in enumerate(zip(thumbnails, reference_ratios, strict=True), 1):
            content.append({'type': 'text', 'text': f'Reference Media:\n- <Picture {index}> [aspect_ratio {ratio}]'})
            if vision:
                content.append({'type': 'image_url', 'image_url': {'url': url}})
        content.append({
            'type': 'text',
            'text': f'User Editing Instruction (JSON string):\n{json.dumps(_tags(prompt), ensure_ascii=False)}\n\n'
                    f'User Aspect Ratio Selection:\n{context["wh_ratio"]}\n\n'
                    'Apply the template and return the required two-field JSON object.',
        })
        if not vision:
            content = '\n\n'.join(part['text'] for part in content)
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': content}]


def parse_result(raw, context):
    try:
        result = json.loads(raw.strip())
        caption = result['expanded_caption'].strip()
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError('助手未返回 MiniMax 的画面描述 JSON') from error
    if not 1 <= len(caption) <= 12000 or re.search(r'</?think\b', caption, re.I):
        raise ValueError('MiniMax 扩写正文无效')
    if any(text not in caption for text in context['protected_text']):
        raise ValueError('优化结果遗漏了用户指定的画面文字')
    count = context['input_image_count']
    ratio_key = 'target_aspect_ratio' if count else 'aspect_ratio'
    if set(result) != {'expanded_caption', ratio_key}:
        raise ValueError('助手未返回 MiniMax 规定的两个 JSON 字段')
    ratio = result[ratio_key]
    if not isinstance(ratio, str) or not re.fullmatch(r'[1-9]\d*:[1-9]\d*', ratio):
        raise ValueError('MiniMax 扩写画幅格式有误')
    if count and ratio != context['wh_ratio']:
        raise ValueError('优化结果改变了用户已选择的画幅')
    caption = _tags(caption)
    actual = set(re.findall(r'<Picture (\d+)>', caption))
    required = set(re.findall(r'<Picture (\d+)>', _tags(context['raw_prompt']))) if count else set()
    if not required <= actual or any(not 1 <= int(tag) <= count for tag in actual):
        raise ValueError('优化结果改变了参考图编号')
    return {'rewritten_prompt': caption, 'wh_ratio': context['wh_ratio']}
