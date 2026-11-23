"""局部编辑的原生蒙版/放置关键帧契约，与上游ObjectPlacement一致。"""
from __future__ import annotations

import json
import math
import re


def keyframes(value, painted=False):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 64:
        raise ValueError('区域关键帧最多64个')
    if len(json.dumps(value)) > 512 * 1024:
        raise ValueError('区域关键帧总量不能超过512KB')
    result, frames = [], set()
    for point in value:
        if not isinstance(point, dict) or type(point.get('frame')) is not int or point['frame'] < 0 or point['frame'] in frames:
            raise ValueError('区域关键帧帧号无效或重复')
        frame = point['frame']
        frames.add(frame)
        if painted:
            width, height, runs = point.get('width'), point.get('height'), point.get('runs')
            if any(type(n) is not int or not 1 <= n <= 256 for n in (width, height)) or not isinstance(runs, list) or len(runs) % 2:
                raise ValueError('涂画蒙版尺寸或数据无效')
            end = 0
            for start, length in zip(runs[::2], runs[1::2]):
                if type(start) is not int or type(length) is not int or start < end or length <= 0 or start + length > width * height:
                    raise ValueError('涂画蒙版数据须有序且位于画面内')
                end = start + length
            result.append(dict(frame=frame, width=width, height=height, runs=list(runs)))
        else:
            values = [point.get(k) for k in ('x', 'y', 'width', 'height')]
            if any(type(n) not in (float, int) or not math.isfinite(n) for n in values):
                raise ValueError('放置框坐标无效')
            x, y, width, height = values
            if not (0 <= x < 1 and 0 <= y < 1 and width > 0 and height > 0 and x + width <= 1 + 1e-6 and y + height <= 1 + 1e-6):
                raise ValueError('放置框必须位于画面内')
            result.append(dict(frame=frame, x=x, y=y, width=width, height=height))
    return sorted(result, key=lambda p: p['frame'])


def apply_region(graph, settings, title, drop_nodes):
    """输入帧号相对所选片段；先跟踪完整片段，再按上下文循环切片。"""
    node = lambda name: title(graph, name)
    inputs = lambda name: graph[node(name)]['inputs']
    plan = inputs('Object Swap Plan (what to change)')
    grow = inputs('Grow mask')
    grey = inputs('Turn it grey (shape and movement only)')
    slice_mask = lambda mask: {'class_type': 'MiniMaxH3ContexLoopMaskSlice', 'inputs': {
        'mask': mask, 'state': [node('Current Clip'), 0], 'source_fps': 24}}
    if settings['edit_mode'] == 'change' and settings['paint']:
        paint = json.dumps(settings['paint'], separators=(',', ':'))
        plan['paint'] = paint
        inputs('SAM 3.1 track it')['images'] = [node("SAM video (1008 px, SAM's own size)"), 0]
        inputs('Tracked area')['hold_frames'] = 0
        graph['object_paint'] = {'class_type': 'H3PaintedEditArea', 'inputs': {
            'tracked': [node('Tracked area'), 0], 'paint': paint, 'start_frame': 0,
            'width': [node('Object Swap Plan (what to change)'), 1],
            'height': [node('Object Swap Plan (what to change)'), 2]}}
        graph['object_paint_clip'] = slice_mask(['object_paint', 0])
        grow['mask'] = ['object_paint_clip', 0]
        for name, output in [('mask', 0), ('size', 1)]:
            key = 'object_tight_' + name
            graph[key] = slice_mask([node('Tracked area, tight (for the grey shape)'), output])
            grey[name] = [key, 0]
    if settings['edit_mode'] != 'add':
        return
    placement = json.dumps(settings['placement'], separators=(',', ':'))
    plan.update(placement=placement, action=settings['action'], keep_outline=False,
                change_to=re.sub(r'^(?:add|insert|put)\s+', '', settings['change_to'], flags=re.I))
    moving = bool(re.search(r'\b(?:in[ -]sync|same (?:dance )?routine|synchroni[sz](?:ed|e|ing))\b', settings['action'], re.I))
    removed = {node(name) for name in ('SAM frames for this clip', 'Tracked area',
               'Tracked area, tight (for the grey shape)', 'Turn it grey (shape and movement only)')}
    if moving:
        inputs('SAM: what to change')['text'] = 'person'
        inputs('SAM 3.1 track it')['images'] = [node("SAM video (1008 px, SAM's own size)"), 0]
        graph['object_moving_area'] = {'class_type': 'H3AddMovingArea', 'inputs': {
            'images': [node("SAM video (1008 px, SAM's own size)"), 0],
            'track_data': [node('SAM 3.1 track it'), 0], 'placement': placement, 'start_frame': 0}}
        graph['object_placement'] = slice_mask(['object_moving_area', 0])
    else:
        graph['object_placement'] = {'class_type': 'H3ObjectPlacementMask', 'inputs': {
            'images': [node('Source clip (frames + audio)'), 0],
            'start_frame': [node('Clip start frame'), 1], 'placement': placement}}
        removed.update(node(name) for name in ('SAM 3.1', 'SAM: what to change',
                       "SAM video (1008 px, SAM's own size)", 'SAM 3.1 track it'))
    grow.update(mask=['object_placement', 0], expand=0 if moving else {'tight': 0, 'normal': 2, 'loose': 4}[settings['margin']])
    drop_nodes(graph, removed)
