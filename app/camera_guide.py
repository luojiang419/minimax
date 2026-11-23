"""为单图Ref2VA准备固定机位或已校验动作参考；默认不启用。"""
from __future__ import annotations

import copy
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from . import prompt_intent
from .process_lock import InterProcessLock

PROFILE = 'static-scene-reference-v1'
MOTION_PROFILE = 'subject-left-to-right-v1'
SECTIONS = ('subject_definitions', 'summary', 'retention_analysis',
            'detailed_description', 'overall_soundscape', 'non_diegetic_music')


def _sections(text: str) -> dict[str, str] | None:
    matches = list(re.finditer(r'(?m)^('+'|'.join(SECTIONS)+r'):[ \t]*', text))
    if tuple(match.group(1) for match in matches) != SECTIONS:
        return None
    return {match.group(1): text[match.end():matches[i+1].start() if i+1 < len(matches) else len(text)].strip()
            for i, match in enumerate(matches)}


def stationary_shot_requested(brief: str) -> bool:
    if not prompt_intent.static_requested(brief) or not prompt_intent.single_requested(brief):
        return False
    clauses = [part for part in prompt_intent.positive_clauses(brief)
               if not re.search(r'不能|不许|不允许|\bcannot\b', part)]
    if any(re.search(r'走动|走到|行走|迈步|跳舞|舞蹈|跳跃|起身|转身|\b(?:walk\w*|run\w*|danc\w*)\b', part)
           for part in clauses):
        return False
    return any(re.search(r'原地静止|全程原地|站在原地|保持原地|站立不动|\b(?:stands? still|stays? in place|remains? in place)\b', part)
               for part in clauses)


def bind_camera_guide(text: str, *, motion=False) -> str:
    sections = _sections(text)
    if not sections or '<Picture 1>' not in text or re.search(r'<Video \d+>', text):
        raise ValueError('固定构图参考需要有效的单图Ref2VA提示词')
    if motion:
        sections['subject_definitions'] += (
            '\n<Video 1> is a verified left-to-right motion and fixed-camera reference prepared from '
            'a previous generation with the same <Picture 1>. It supplies genuine alternating steps, '
            'the full screen-left to screen-right path and the final stop on the right. '
            'The requested target identity and clothing still follow <Picture 1>; the guide has no audio.')
        sections['summary'] += ' Reference the complete left-to-right path and fixed framing of <Video 1>.'
        sections['retention_analysis'] += (
            '\n<Video 1> (motion and camera reference throughout [Shot 1]): partially_preserved - '
            'retain the alternating gait, left-to-right path, final right-side stop and unmoving camera; '
            'all explicit user changes take precedence.')
        prefix = ('[Shot 1] The subject completes the full left-to-right path demonstrated in <Video 1>, '
                  'genuinely stepping across the middle to the right-side endpoint and stopping there. '
                  'The camera holds the identical framing throughout. ')
    else:
        sections['subject_definitions'] += (
            '\n<Video 1> is a still-image camera-framing guide derived from <Picture 1>; '
            'it supplies the unchanged full-body shot scale, camera position and background layout throughout the take. '
            'It has no audio and is not an editing source; the target presenter performs the requested live speech, '
            'micro-expressions and small hand gestures rather than copying a frozen person.')
        sections['summary'] += ' The unchanged camera composition is referenced from <Video 1> for the whole take.'
        sections['retention_analysis'] += (
            '\n<Video 1> (camera and composition reference throughout [Shot 1]): partially_preserved - '
            'retain only the fixed camera, shot scale and scene anchors; animate the presenter according to the user request.')
        prefix = ('[Shot 1] The camera holds the identical composition shown in <Video 1> for the entire take; '
                  'the presenter still speaks and makes the requested subtle movements. ')
    sections['detailed_description'], count = re.subn(
        r'\[Shot 1\]', prefix,
        sections['detailed_description'], count=1)
    if not count:
        raise ValueError('固定构图参考缺少连续首镜')
    return '\n\n'.join(f'{key}:\n{sections[key]}' for key in SECTIONS)


def _visual_clauses(brief: str) -> list[str]:
    visual = re.sub(r'【[^】]*】|<d>.*?</d>', '', brief, flags=re.S)
    return [part for part in prompt_intent.positive_clauses(visual)
            if not re.search(r'不能|不许|不允许|不再|不准|不会|\bcannot\b', part)]


def left_to_right_walk_requested(brief: str) -> bool:
    if not prompt_intent.static_requested(brief) or not prompt_intent.single_requested(brief):
        return False
    clauses = _visual_clauses(brief)
    # 已校验模板不能覆盖用户更具体的步数、速度、坐标、折返或表演要求。
    number = r'(?:\d+(?:\.\d+)?|[零一二两三四五六七八九十百千万半]+)'
    forbidden = (rf'{number}\s*%|百分之|分之|(?:前|第|约){number}\s*秒|{number}\s*秒内|'
                 rf'{number}\s*步|快速|快步|慢慢|缓慢|奔跑|跑步|'
                 r'倒退|倒着|跳舞|折返|往返|来回|返回|回到|看向镜头|看着镜头|面向镜头|'
                 r'\b(?:fast|quick\w*|slow\w*|run\w*|backward\w*|return\w*|danc\w*|jump\w*|halfway)\b|'
                 r'\b(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+(?:steps?|strides?|seconds?)\b|'
                 r'\b(?:look\w*\s+at|fac\w*|eye\s+contact\s+with)\s+(?:the\s+)?camera\b|'
                 r'\b(?:x|y)\s*[:=]\s*\d')
    if any(re.search(forbidden, part) for part in clauses):
        return False
    return any(re.search(r'走|迈步|\bwalk\w*\b', part)
               and re.search(r'从.{0,8}左.{0,30}(?:到|往|向|至).{0,8}右|'
                             r'from\s+(?:screen\s+)?left\b.{0,35}\bto\s+(?:screen\s+)?right\b', part)
               for part in clauses)


def _image_hash(req, input_dir: Path) -> str:
    image = (input_dir/req.reference_images[0]).resolve()
    if not image.is_relative_to(input_dir.resolve()) or not image.is_file():
        raise ValueError('固定构图参考的原图无效或不存在')
    if image.stat().st_size > 20*1024*1024:
        raise ValueError('固定构图参考的原图过大')
    return hashlib.sha256(image.read_bytes()).hexdigest()


def _attach(req, plan: dict, relative: str, cached: dict, *, motion=False):
    compiled = bind_camera_guide(req.prompt, motion=motion)
    metadata = {**cached, 'video': relative, 'derived_from': req.reference_images[0],
                'kind': 'motion_and_camera' if motion else 'static_camera',
                'original_prompt_sha256': hashlib.sha256(req.prompt.encode()).hexdigest(),
                'render_prompt': compiled, 'render_prompt_sha256': hashlib.sha256(compiled.encode()).hexdigest(),
                'postprocessing_applied': False}
    updated_plan = copy.deepcopy(plan)
    updated_plan['camera_guide'] = metadata
    return replace(req, prompt=compiled, reference_videos=(relative,)), updated_plan


def _registered_motion(req, brief: str, plan: dict, settings: dict, input_dir: Path):
    entries = settings.get('motion_guides', [])
    if not entries or not left_to_right_walk_requested(brief):
        return req, plan
    if not isinstance(entries, list):
        raise ValueError('动作参考登记配置无效')
    image_hash = _image_hash(req, input_dir)
    entry = next((row for row in entries if isinstance(row, dict)
                  and row.get('image_sha256') == image_hash and row.get('direction') == 'left_to_right'
                  and row.get('duration') == req.duration), None)
    if not entry:
        return req, plan
    relative = str(entry.get('video') or '')
    video = (input_dir/relative).resolve()
    if (not relative.startswith('h3_refs/') or not video.is_relative_to(input_dir.resolve())
            or video.suffix.lower() not in ('.mp4', '.mov') or not video.is_file()):
        raise ValueError('已登记动作参考路径无效')
    actual_hash = hashlib.sha256(video.read_bytes()).hexdigest()
    if actual_hash != entry.get('sha256'):
        raise ValueError('已登记动作参考校验失败，未提交生成')
    identity = {'profile': MOTION_PROFILE, 'image_sha256': image_hash, 'duration': req.duration,
                'direction': 'left_to_right', 'source_job': entry.get('source_job')}
    return _attach(req, plan, relative, {'identity': identity, 'sha256': actual_hash}, motion=True)


def prepare(req, brief: str, plan: dict, root: Path, input_dir: Path, *, acceleration_mode=None):
    """返回实际渲染请求及可追溯元数据；保留调用方原始请求/素材列表。"""
    if plan.get('camera_guide_mode') == 'text_only':
        return req, plan
    config = root/'config/camera-guide.json'
    if not config.exists():
        return req, plan
    settings = json.loads(config.read_text(encoding='utf-8'))
    if not isinstance(settings, dict) or not isinstance(settings.get('enabled', False), bool):
        raise ValueError('固定构图参考配置无效')
    if not settings.get('enabled'):
        return req, plan
    if (req.mode != 'references' or req.reference_model != 'ref2va' or len(req.reference_images) != 1
            or req.reference_videos or req.reference_audios or req.depth_control or req.control_video
            or req.memory_chunk_rows or acceleration_mode == 'vsa_4step' or '9:16' not in req.resolution
            or not 2 <= req.duration <= 15
            or not _sections(req.prompt) or re.search(r'<Video \d+>', req.prompt)):
        return req, plan
    # RGB参考只能用于保持原图内容；明确改背景/服装等请求不得被旧画面约束覆盖。
    if any(re.search(r'替换|更换|换成|改成|改为|变成|移除|去掉|\b(?:replace|swap|remove)\b', part)
           for part in _visual_clauses(brief)):
        return req, plan
    if not stationary_shot_requested(brief):
        return _registered_motion(req, brief, plan, settings, input_dir)
    image = (input_dir/req.reference_images[0]).resolve()
    image_hash = _image_hash(req, input_dir)
    frames = int(req.duration*24)
    identity = {'profile': PROFILE, 'image_sha256': image_hash, 'frames': frames,
                'fps': 24, 'width': 352, 'height': 640}
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    folder = input_dir/'h3_refs/camera-guides'
    if not folder.resolve().is_relative_to(input_dir.resolve()):
        raise ValueError('固定构图参考缓存目录不安全')
    video = folder/f'{key}.mp4'
    receipt = folder/f'{key}.json'
    with InterProcessLock(root/f'outputs/runtime/camera-guides/{key}.lock', 70):
        try:
            cached = json.loads(receipt.read_text(encoding='utf-8')) if receipt.exists() else {}
            if not isinstance(cached, dict):
                cached = {}
        except (OSError, ValueError):
            cached = {}
        valid = (cached.get('identity') == identity and video.is_file()
                 and cached.get('sha256') == hashlib.sha256(video.read_bytes()).hexdigest())
        if not valid:
            ffmpeg = shutil.which('ffmpeg')
            if not ffmpeg:
                raise ValueError('未找到ffmpeg，无法准备固定构图参考')
            folder.mkdir(parents=True, exist_ok=True)
            temporary = folder/f'{key}.tmp.mp4'
            try:
                result = subprocess.run([
                    ffmpeg, '-nostdin', '-v', 'error', '-y', '-loop', '1', '-i', str(image),
                    '-vf', 'scale=352:640:force_original_aspect_ratio=increase,crop=352:640',
                    '-frames:v', str(frames), '-r', '24', '-an', '-c:v', 'libx264',
                    '-crf', '18', '-pix_fmt', 'yuv420p', str(temporary),
                ], capture_output=True, timeout=60,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                if result.returncode or not temporary.is_file() or not temporary.stat().st_size:
                    raise ValueError('固定构图参考编码失败，未提交生成')
                temporary.replace(video)
                cached = {'identity': identity, 'sha256': hashlib.sha256(video.read_bytes()).hexdigest()}
                temp_receipt = receipt.with_suffix('.json.tmp')
                temp_receipt.write_text(json.dumps(cached, ensure_ascii=False), encoding='utf-8')
                temp_receipt.replace(receipt)
            finally:
                temporary.unlink(missing_ok=True)
    relative = video.relative_to(input_dir).as_posix()
    return _attach(req, plan, relative, cached)
