"""演员区域快照、预览及保留镜头的时间对齐；不推断演员身份。"""

import math
from itertools import pairwise
from pathlib import Path


def validate_regions(value, duration):
    if not isinstance(value, list) or not 1 <= len(value) <= 24:
        raise ValueError("请添加1–24段演员区域")
    result = []
    frames = math.floor(duration * 24 + 1e-6)
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("演员区域格式无效")  # noqa: TRY004 - API校验统一返回400
        times = [item.get("start"), item.get("end")]
        box = item.get("box")
        if any(isinstance(x, bool) or not isinstance(x, (float, int)) or not math.isfinite(x) for x in times):
            raise ValueError("演员区域时间必须为有效秒数")
        start, end = (round(x * 24) for x in times)
        if not 0 <= start < end <= frames:
            raise ValueError("演员区域时间超出选中区间，请按相对时间填写")
        if not isinstance(box, list) or len(box) != 4 or any(
            isinstance(x, bool) or not isinstance(x, (float, int)) or not math.isfinite(x) or not 0 <= x <= 1 for x in box
        ):
            raise ValueError("演员范围需要0–1归一化坐标")
        left, top, right, bottom = box
        if right - left < .01 or bottom - top < .01:
            raise ValueError("演员范围过小或坐标倒置")
        if (right - left) * (bottom - top) > .8:
            raise ValueError("演员范围过大，请保留足够背景用于校正镜头")
        fill = item.get("fill", "auto")
        if fill not in {"track", "auto", "crop", "box"}:
            raise ValueError("遮罩修正方式无效")
        result.append({"start": start / 24, "end": end / 24, "box": box, "fill": fill})
    result.sort(key=lambda item: item["start"])
    if any(a["end"] > b["start"] for a, b in pairwise(result)):
        raise ValueError("演员区域时间不可重叠；同一镜头请用一个覆盖运动范围的选区")
    return result


def read_video(path, size=None):
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(path))
    frames = []
    try:
        if abs(cap.get(cv2.CAP_PROP_FPS) - 24) > .01:
            raise ValueError("演员区域视频需要对齐24 FPS")
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if size:
                frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
            frames.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    finally:
        cap.release()
    if not frames:
        raise ValueError("无法解码演员区域视频")
    return np.stack(frames)


def encode_video(frames, path, ffmpeg):
    import subprocess

    height, width = frames.shape[1:3]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(ffmpeg), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                    "-s", f"{width}x{height}", "-r", "24", "-i", "pipe:0", "-an", "-c:v", "libx264",
                    "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)],
                   input=frames.tobytes(), capture_output=True, check=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def neutralize(frames, masks, regions):
    import cv2
    import numpy as np

    output = frames.copy()
    selected = np.zeros(frames.shape[:3], np.uint8)
    height, width = frames.shape[1:3]
    stats = []
    for region in regions:
        first, last = round(region["start"] * 24), round(region["end"] * 24)
        left, top, right, bottom = region["box"]
        left, top = int(left * width), int(top * height)
        right, bottom = math.ceil(right * width), math.ceil(bottom * height)
        counts = []
        for index in range(first, last):
            if region["fill"] == "box":
                selected[index, top:bottom, left:right] = 255
            elif region["fill"] == "track":
                selected[index] = (masks[index] > 0) * 255
            else:
                selected[index, top:bottom, left:right] = (masks[index, top:bottom, left:right] > 60) * 255
                selected[index] = cv2.dilate(selected[index], np.ones((3, 3), np.uint8))
            counts.append(int(np.count_nonzero(selected[index])))
            output[index][selected[index] > 0] = (128, 128, 128)
        missing = sum(count < 16 for count in counts)
        nonzero = [count for count in counts if count >= 16]
        jumps = [max(a, b) / max(1, min(a, b)) for a, b in pairwise(nonzero)]
        frame_area = height * width
        stats.append({"start": region["start"], "end": region["end"], "fill": region["fill"],
                      "frames": last - first, "missing_frames": missing,
                      "missing_times": [(first + offset) / 24 for offset, count in enumerate(counts) if count < 16],
                      "min_coverage": min(counts) / max(1, (right - left) * (bottom - top)),
                      "max_area_jump": max(jumps, default=1),
                      "max_frame_coverage": max(counts, default=0) / max(1, frame_area)})
    return output, selected, stats


def _tracked_composite(source, generated, mapping, active, source_masks, generated_masks,
                       generated_masks_mapped=False):
    """只回贴跟踪人物区域；区域外逐像素继承源帧。"""
    import cv2
    import numpy as np

    if source_masks.shape != source.shape[:3]:
        raise ValueError("源演员遮罩尺寸与视频不匹配，请重新准备")
    expected_generated_mask_shape = source.shape[:3] if generated_masks_mapped else generated.shape[:3]
    if generated_masks.shape != expected_generated_mask_shape:
        raise ValueError("生成人物遮罩尺寸与视频不匹配")
    output = source.copy()
    effective = np.zeros(source.shape[:3], np.uint8)
    kernel = np.ones((5, 5), np.uint8)
    edited_pixels = 0
    for index in np.flatnonzero(active):
        generated_index = mapping[index]
        generated_mask = generated_masks[index] if generated_masks_mapped else generated_masks[generated_index]
        mask = np.maximum(source_masks[index], generated_mask).astype(np.uint8)
        if np.count_nonzero(mask) < 16:
            raise ValueError(f"{index / 24:.3f}秒未跟踪到替换人物，请重新框选该镜头")
        mask = cv2.dilate((mask > 0).astype(np.uint8) * 255, kernel, iterations=1)
        alpha = cv2.GaussianBlur(mask, (7, 7), 0).astype(np.float32) / 255
        effective[index] = (alpha > 0).astype(np.uint8) * 255
        edited_pixels += int(np.count_nonzero(effective[index]))
        alpha = alpha[:, :, None]
        output[index] = np.rint(
            generated[generated_index].astype(np.float32) * alpha
            + source[index].astype(np.float32) * (1 - alpha)
        ).astype(np.uint8)
    outside = effective == 0
    outside_error = int(np.max(np.abs(output.astype(np.int16) - source.astype(np.int16))[outside])) if np.any(outside) else 0
    return output, effective, {
        "edited_pixels": edited_pixels,
        "edited_fraction": edited_pixels / max(1, int(np.count_nonzero(active)) * source.shape[1] * source.shape[2]),
        "outside_mask_source_max_error": outside_error,
    }


def align_region_result(source, generated, regions, source_masks=None, generated_masks=None,
                        generated_masks_mapped=False):
    """按背景匹配单调帧序列；未选镜头直接用原帧，拒绝明显错场景。"""
    import cv2
    import numpy as np

    count, total = len(source), len(generated)
    active = np.zeros(count, dtype=bool)
    costs = np.empty((count, total), np.float32)
    descriptors = [cv2.resize(cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY), (32, 24)).astype(np.float32) / 255 for frame in generated]
    for index, frame in enumerate(source):
        area = np.ones((24, 32), bool)
        for region in regions:
            if region["start"] <= index / 24 < region["end"]:
                active[index] = True
                left, top, right, bottom = region["box"]
                area[int(top * 24):math.ceil(bottom * 24), int(left * 32):math.ceil(right * 32)] = False
        target = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY), (32, 24)).astype(np.float32) / 255
        if np.count_nonzero(area) < 96:
            raise ValueError("演员范围过大，无法根据背景校正镜头；请缩小范围")
        for other, descriptor in enumerate(descriptors):
            costs[index, other] = np.mean(np.abs(target[area] - descriptor[area]))
    # 单调动态规划允许少量重复/跳过帧，禁止重排动作或跨远距离镜头匹配。
    accumulated = np.full((count + 1, total + 1), np.inf)
    accumulated[0, 0] = 0
    parents = np.zeros((count, total), np.uint8)
    for i in range(count):
        for j in range(max(0, i - 12), min(total, i + 13)):
            candidates = [accumulated[i, j], accumulated[i, j + 1] + .015, accumulated[i + 1, j] + .015]
            choice = int(np.argmin(candidates))
            accumulated[i + 1, j + 1] = candidates[choice] + costs[i, j]
            parents[i, j] = choice
    if not np.isfinite(accumulated[count, total]):
        raise ValueError("生成视频时长变化过大，无法校正镜头")
    matches = [[] for _ in range(count)]
    i, j = count - 1, total - 1
    while i >= 0 and j >= 0:
        matches[i].append(j)
        choice = parents[i, j]
        if choice == 0:
            i, j = i - 1, j - 1
        elif choice == 1:
            i -= 1
        else:
            j -= 1
    mapping = [min(options, key=lambda k: costs[index, k]) if options else 0 for index, options in enumerate(matches)]
    if any(b < a for a, b in pairwise(mapping)):
        raise ValueError("生成镜头顺序与原片不一致，无法校正")
    distances = []
    for index in range(count):
        if active[index]:
            distance = float(costs[index, mapping[index]])
            distances.append(distance)
            if distance > .24:
                raise ValueError(f"{index / 24:.3f}秒生成画面与源镜头不匹配，请调整演员范围或重新生成")
    composite = None
    if source_masks is not None or generated_masks is not None:
        if source_masks is None or generated_masks is None:
            raise ValueError("跟踪式合成需要同时提供源人物与生成人物遮罩")
        output, effective, composite = _tracked_composite(
            source, generated, mapping, active, source_masks, generated_masks,
            generated_masks_mapped=generated_masks_mapped,
        )
    else:
        output = source.copy()
        for index in np.flatnonzero(active):
            output[index] = generated[mapping[index]]
        effective = None
    plan = {"schema": "clone.region-alignment/v2" if composite else "clone.region-alignment/v1",
            "source_frames": count, "mapping": mapping,
            "preserved_frames": int(np.count_nonzero(~active)), "max_background_error": max(distances, default=0),
            "method": "monotonic_tracked_mask_composite" if composite else "monotonic_background_match",
            "background_source_preserved": bool(composite), "motion_pixel_exact": False}
    if composite:
        plan["composite"] = composite
        plan["effective_masks"] = effective
    return output, plan


def region_prompt(person, duration, regions):
    from .clone_prompt_compiler import clean, normalize_attributes, timestamp

    images = person.get("prepared_images") or person["images"]
    tags = ", ".join(f"<Picture {i + 1}>" for i in range(len(images)))
    attributes = "; ".join(f"{k}: {v}" for k, v in normalize_attributes(person.get("appearance_attributes")).items())
    starts = sorted({0.0, *(r["start"] for r in regions), *(r["end"] for r in regions if r["end"] < duration)})
    shots = []
    for index, start in enumerate(starts):
        active = next((r for r in regions if r["start"] <= start < r["end"]), None)
        action = ("Replace ONLY the moving neutral-gray performer with <Subject 1>, keeping the source trajectory, airborne poses, body scale, camera distance, occlusion and background. The reference-photo pose and background do not transfer."
                  if active else "Retain this unmasked source shot and all its people unchanged. They are not the target performer.")
        shots.append(("[Shot 1] " if index == 0 else f"[Shot {index + 1}] At {timestamp(start)}, ") + action)
    return f"""subject_definitions
<Subject 1> is ONE target performer defined by {tags}, showing different views of the same person. Identity and clothing: {clean(person.get('description')) or 'as shown in the assigned pictures'}. {attributes}
<Video 1> is the source performance with ONLY the selected actor's appearance removed to a neutral-gray edit placeholder. Its background, other people, motion and camera provide the source scene.

summary
[video editing] The target video is an edited version of <Video 1>. Replace only the neutral-gray performer with <Subject 1> in the {duration:.3f}-second clip, preserving the source actions and scene.

retention_analysis
<Subject 1>: fully_preserved — transfer the target's complete visible identity, body appearance and garments to each gray performer region, including wide shots and jumps.
<Video 1>: partially_preserved — preserve the source scene, unselected people, motion and cuts; replace only the gray performer. Never render a gray silhouette or insert a reference-photo studio shot.

detailed_description
{chr(10).join(shots)}
Preserve the source trajectory, screen size and corresponding pose at each time. Keep both feet airborne when the source is airborne; do not interpret bent airborne legs as sitting. No extra people, invented cuts or speech.

overall_soundscape
Natural scene ambience and movement, no invented speech.

non_diegetic_music
N/A"""
