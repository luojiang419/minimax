"""本地图片模型的干净输入与编辑指令；标定和蒙版只用于宿主回填。"""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image


def compile_request(model: str, images: list[Path], contract: dict):
    if contract.get('version') != 1 or not contract.get('edits'):
        raise ValueError('此任务使用旧版定位协议，请保留工程并重新提交生成')
    with Image.open(images[0]) as source:
        width, height = source.size
    if list(contract.get('canvas', [])) != [width, height]:
        raise ValueError('编辑合同与原图尺寸不一致，请重新提交生成')
    paths = [images[0]]
    mapping = {1: 1}
    for edit in contract['edits']:
        for number in edit.get('reference_indices', []):
            if not isinstance(number, int) or not 3 <= number <= len(images):
                raise ValueError('编辑参考图编号无效')
            path = images[number - 1]
            if path.name in {'guide.png', 'annotated.png', 'allowed.png'}:
                raise ValueError('定位图不能作为内容参考图')
            if number not in mapping:
                mapping[number] = len(paths) + 1
                paths.append(path)
    if len(paths) > 16:
        raise ValueError('本次编辑参考图超过 16 张')
    minimax = model == 'minimax-image'

    def tag(number):
        return f'<Picture {number}>' if minimax else f'<image{number}>' if len(paths) > 1 else '图像'

    def instruction(text, references):
        # 用户引用按该区域的参考图次序重绑；引号内的实际画面文字逐字保留。
        pattern = r'“[^”]*”|「[^」]*」|"[^"\n]*"|\'[^\'\n]*\'|(?:参考图\s*|图)(\d+)|<(?:Picture\s*|image)(\d+)>'

        def replace(match):
            number = next((int(value) for value in match.groups() if value), None)
            if number is None:
                return match[0]
            if not references and number == 1:
                return tag(1)
            if not 1 <= number <= len(references):
                raise ValueError('修改要求引用了未添加的参考图，请核对该区域的参考图编号')
            return tag(mapping[references[number - 1]])

        return re.sub(pattern, replace, text, flags=re.I).strip()

    definitions, changes = [], []
    for index, edit in enumerate(contract['edits'], 1):
        x, y, w, h = edit['bbox_in_input_canvas']
        if min(x, y) < 0 or min(w, h) <= 0 or x+w > width or y+h > height:
            raise ValueError('编辑目标超出当前输入画布')
        bounds = f'{x/width*100:.1f}%–{(x+w)/width*100:.1f}%, {y/height*100:.1f}%–{(y+h)/height*100:.1f}%'
        refs = edit.get('reference_indices', [])
        requested = instruction(edit.get('instruction', ''), refs)
        if not requested:
            requested = ('Replace the target using its bound reference, preserving the surrounding design.' if minimax
                         else '使用绑定参考替换目标主体，保留周围设计。')
            requested += ' ' + edit.get('style', '')
            if refs:
                requested += (' Match the reference pose.' if edit.get('pose') == 'reference' else ' Adapt the pose to this location.') if minimax else (' 保留参考动作。' if edit.get('pose') == 'reference' else '在此位置重新编排动作。')
                if edit.get('background') == 'reference':
                    requested += ' Use the reference background.' if minimax else '采用参考背景。'
        if minimax:
            definitions.append(f'The user-selected target within {tag(1)} at horizontal and vertical ranges {bounds} is <Subject {index}>.')
            for number in refs:
                definitions.append(f'{tag(mapping[number])} supplies only the requested reference properties for <Subject {index}>.')
            changes.append(f'<Subject {index}> is partially preserved, with this requested change: {requested}')
        else:
            reference_roles = ' '.join(f'{tag(mapping[number])}仅提供本条要求指定的内容、属性或身份参考。' for number in refs)
            changes.append(f'在{tag(1)}横向、纵向范围{bounds}内执行：{requested} {reference_roles}')
    if minimax:
        prompt = ' '.join(definitions) + f' The target image retains the complete canvas, framing and panel layout of {tag(1)}. '
        prompt += ' '.join(changes)
        prompt += ' All untargeted content, identities, poses and existing lettering remain unchanged. Each target stays in its original panel. Adjacent edits form continuous objects, shading and occlusions. Visible lettering changes only when explicitly requested; editing metadata is never visible artwork.'
    else:
        prompt = '仅按以下要求编辑原图：' + ' '.join(changes)
        prompt += ' 保持底图完整画幅、构图与各分图位置，未指定的内容、人物身份、动作和原有文字均不变。相邻修改自然衔接，不分框拼贴。只有用户明确要求的文字才写入画面。'
    return prompt, paths
