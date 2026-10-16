"""仅合成指定对象；未编辑像素和显式保护区直接来自原片。"""

from __future__ import annotations

import math

import cv2
import numpy as np


def validate_preservation(value, duration):
    if not isinstance(value, dict):
        raise TypeError("请先选择替换对象与需要保护的字幕区域")
    result = {}
    for key, minimum, maximum in (("targets", 1, 9), ("protected", 0, 24)):
        items = value.get(key, [])
        if not isinstance(items, list) or not minimum <= len(items) <= maximum:
            raise ValueError("请选择 1–9 个替换对象；保护区域最多 24 个")
        normalized = []
        for item in items:
            if not isinstance(item, dict):
                raise TypeError("区域格式无效")
            box = item.get("box")
            if not isinstance(box, list) or len(box) != 4 or any(
                isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not 0 <= x <= 1
                for x in box
            ):
                raise ValueError("区域需要 0–1 归一化坐标")
            left, top, right, bottom = box
            if right - left < .01 or bottom - top < .01:
                raise ValueError("区域过小或坐标倒置")
            start, end = item.get("start", 0), item.get("end", duration)
            if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in (start, end)):
                raise ValueError("区域时间无效")
            if not 0 <= start < end <= duration:
                raise ValueError("区域时间超出原片区间")
            normalized.append({"box": list(box), "start": float(start), "end": float(end)})
        result[key] = normalized
    return result


def protection_mask(shape, regions, seconds):
    height, width = shape
    mask = np.zeros(shape, bool)
    for region in regions:
        if region["start"] <= seconds < region["end"]:
            left, top, right, bottom = region["box"]
            mask[math.floor(top * height):math.ceil(bottom * height),
                 math.floor(left * width):math.ceil(right * width)] = True
    return mask


def composite_subject_frame(source, generated, source_mask, generated_mask, protected, appearance_state=None):
    from .clone_region import match_region_appearance

    if source.shape != generated.shape or source_mask.shape != source.shape[:2] or generated_mask.shape != source.shape[:2] or protected.shape != source.shape[:2]:
        raise ValueError("对象合成帧或遮罩尺寸不一致")
    source_binary = (source_mask > 0).astype(np.uint8)
    generated_binary = (generated_mask > 0).astype(np.uint8)
    if not np.any(source_binary) and not np.any(generated_binary):
        return source.copy(), np.zeros(source.shape[:2], bool)
    radius = max(2, round(min(source.shape[:2]) * .028))
    kernel = np.ones((radius * 2 + 1, radius * 2 + 1), np.uint8)
    source_cover = cv2.dilate(source_binary, kernel, iterations=1)
    source_cover[protected] = 0
    generated_binary[protected] = 0
    effective = (source_cover > 0) | (generated_binary > 0)
    # 目标外形缩小时，原对象占据的位置也属于编辑区。使用生成片中的
    # 对应背景填回该处，避免大块 inpaint 把旧卡通头拖成扇形伪影。
    matched, next_state, _ = match_region_appearance(source, generated, effective.astype(np.uint8) * 255,
                                                    appearance_state or None)
    if appearance_state is not None and next_state is not None:
        appearance_state.clear()
        appearance_state.update(next_state)
    distance = cv2.distanceTransform(effective.astype(np.uint8), cv2.DIST_L2, 5)
    alpha = np.clip(distance / max(1, radius / 2), 0, 1)[:, :, None]
    combined = np.rint(matched.astype(np.float32) * alpha + source.astype(np.float32) * (1 - alpha)).astype(np.uint8)
    output = source.copy()
    output[effective] = combined[effective]
    # 保护区最后恢复：字幕即使覆盖在鸭子身上，也不能被目标遮罩覆盖。
    output[protected] = source[protected]
    effective[protected] = False
    return output, effective
