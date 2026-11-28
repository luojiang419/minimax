"""本地图片模型的干净输入与编辑指令；标定和蒙版只用于宿主回填。"""
from __future__ import annotations

import re
from math import ceil
from pathlib import Path

from PIL import Image, ImageChops


def is_color_edit(text: str) -> bool:
    """保守识别纯改色；这类要求不需要原版整件服装的扩展重构蒙版。"""
    if re.search(r'增加|添加|移除|替换|换装|换成|重设计|款式|版型|长度|延长|缩短|动作|姿势|\b(?:add|remove|replace|resize|length|pose|outfit)\b', text, re.I):
        return False
    return bool(re.search(r'(?:改为|改成|变为|变成|调成|调整为|染成)[^，,。；;\n]{0,8}色(?:[，,。；;!！\s]|$)|\b(?:recolou?r|change (?:only )?(?:the )?colou?r)\b', text, re.I))


def locks_neutral_background(contract: dict) -> bool:
    edits = contract.get('edits', [])
    return bool(edits) and all(is_color_edit(edit.get('instruction', '')) and not re.search(
        r'(?:改为|改成|变为|变成|调成|调整为|染成)[^，,。；;\n]{0,3}(?:白|灰|银|米)色|\b(?:to|in)\s+(?:white|gr[ae]y|silver|ivory)\b',
        edit.get('instruction', ''), re.I) for edit in edits)


def preserve_neutral_background(original: Image.Image, patch: Image.Image):
    """纯改色时保留两图都确认的边缘连通亮中性背景，不推断前景轮廓。"""
    import cv2
    import numpy as np
    source = np.asarray(original.convert('RGB'))
    generated = np.array(patch.convert('RGB').resize(original.size, Image.Resampling.LANCZOS))
    def neutral(pixels):
        return (pixels.min(axis=2) >= 170) & (np.ptp(pixels, axis=2) <= 30)
    eligible = (neutral(source) & neutral(generated)).astype(np.uint8)
    _, labels = cv2.connectedComponents(eligible, connectivity=8)
    border = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    background = np.isin(labels, border[border != 0])
    generated[background] = source[background]
    return Image.fromarray(generated)


def restore_focus(original: Image.Image, patch: Image.Image, box):
    """上下文边缘向内融合，标定目标位于留边内侧，不削弱目标修改。"""
    result = original.convert('RGB')
    width, height = box[2]-box[0], box[3]-box[1]
    patch = patch.convert('RGB').resize((width, height), Image.Resampling.LANCZOS)
    feather = 24
    xs = [min(255, round(255*x/feather) if box[0] > 0 else 255,
              round(255*(width-1-x)/feather) if box[2] < result.width else 255) for x in range(width)]
    ys = [min(255, round(255*y/feather) if box[1] > 0 else 255,
              round(255*(height-1-y)/feather) if box[3] < result.height else 255) for y in range(height)]
    horizontal = Image.new('L', (width, 1)); horizontal.putdata(xs)
    vertical = Image.new('L', (1, height)); vertical.putdata(ys)
    alpha = ImageChops.darker(horizontal.resize((width, height), Image.Resampling.NEAREST),
                             vertical.resize((width, height), Image.Resampling.NEAREST))
    result.paste(patch, box[:2], alpha)
    return result


def focus_canvas(images: list[Path], contract: dict, output: Path):
    """只让生成器看见编辑目标及必要上下文，避免同页相似人物被一起改动。"""
    if contract.get('version') != 1 or not contract.get('edits'):
        return images, contract, None
    # 原版整件大衣重构允许衣摆越出原框，不能用局部裁片截断这项能力。
    if contract.get('coherent') and any(re.search(r'大衣|长裙|长款|延长|\b(?:overcoat|trench|gown|lengthen)\b',
                                                edit.get('instruction', ''), re.I) for edit in contract['edits']):
        return images, contract, None
    with Image.open(images[0]) as source:
        width, height = source.size
        if list(contract.get('canvas', [])) != [width, height]:
            raise ValueError('编辑合同与原图尺寸不一致，请重新提交生成')
        boxes = [edit['bbox_in_input_canvas'] for edit in contract['edits']]
        left, top = min(box[0] for box in boxes), min(box[1] for box in boxes)
        right, bottom = max(box[0]+box[2] for box in boxes), max(box[1]+box[3] for box in boxes)
        if left < 0 or top < 0 or right > width or bottom > height or any(min(box[2:]) <= 0 for box in boxes):
            raise ValueError('编辑目标超出当前输入画布')
        margin = max(32, round(max(right-left, bottom-top)*.12))
        box = (max(0, int(left-margin)), max(0, int(top-margin)), min(width, int(right+margin)), min(height, int(bottom+margin)))
        cw, ch = box[2]-box[0], box[3]-box[1]
        cw, ch = max(cw, ceil(ch/4)), max(ch, ceil(cw/4))
        bx = max(0, min(width-cw, round((box[0]+box[2]-cw)/2)))
        by = max(0, min(height-ch, round((box[1]+box[3]-ch)/2)))
        box = (bx, by, bx+cw, by+ch)
        if (box[2]-box[0])*(box[3]-box[1]) >= width*height*.9:
            return images, contract, None
        path = output / 'edit-base.png'
        source.convert('RGB').crop(box).save(path)
    edits = [{**edit, 'bbox_in_input_canvas': [edit['bbox_in_input_canvas'][0]-box[0],
              edit['bbox_in_input_canvas'][1]-box[1], *edit['bbox_in_input_canvas'][2:]]} for edit in contract['edits']]
    return [path, *images[1:]], {**contract, 'canvas': [box[2]-box[0], box[3]-box[1]], 'edits': edits}, box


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
