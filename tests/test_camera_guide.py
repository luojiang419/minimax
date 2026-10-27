from dataclasses import replace
import json
from pathlib import Path
import shutil
import struct
import subprocess
import zlib

import pytest

from app import camera_guide as guide
from app.h3_workflow import build_prompt, sanitize_request
from app.prompt_optimizer import _prompt_issues


PROMPT = '''subject_definitions:
<Subject 1> is the woman in <Picture 1>.
<Picture 1> defines the person and room.
summary:
[reference generation] A fixed camera records the woman.
retention_analysis:
<Subject 1>: fully_preserved - identity and clothing.
<Picture 1>: fully_preserved - composition.
detailed_description:
[Shot 1] A fixed camera holds the same composition with no cuts. She says <d>[Chinese]家里洗衣机该换了！</d> with small gestures.
overall_soundscape:
Quiet room.
non_diegetic_music:
N/A'''


def request():
    return sanitize_request({'mode': 'references', 'reference_images': ['h3_refs/person.png'],
                             'resolution': '0.6MP 9:16 - 608x1056', 'duration': 2, 'steps': 8,
                             'seed': 2302810001, 'prompt': PROMPT})


@pytest.mark.parametrize('brief', ['固定镜头，保持原地。', '固定拍摄，模特全程原地静止。',
                                  '镜头不动，站在原地。', 'Fixed camera, she stands still.'])
def test_only_explicit_stationary_subject_and_single_fixed_camera_enable_the_profile(brief):
    assert guide.stationary_shot_requested(brief)


@pytest.mark.parametrize('brief', ['固定机位，人物从左往右走到画面右侧，不能站在原地。',
                                  'Fixed camera, the woman walks from left to right.',
                                  '不要固定拍摄，站在原地。', '固定机位，两个镜头，保持原地。',
                                  '保持原地，镜头推进。', '固定机位，人物跳舞。'])
def test_walking_dance_camera_motion_and_explicit_edits_are_not_frozen(brief):
    assert not guide.stationary_shot_requested(brief)


def test_binding_preserves_dialogue_and_has_real_video_definition_and_retention():
    result = guide.bind_camera_guide(PROMPT)
    assert '<d>[Chinese]家里洗衣机该换了！</d>' in result
    manifest = [{'tag': '<Picture 1>', 'kind': 'Picture', 'role': 'visual_reference'},
                {'tag': '<Video 1>', 'kind': 'Video', 'role': 'camera_reference'}]
    assert not _prompt_issues(result, {'mode': 'references', 'manifest': manifest,
                                     'duration': 2, 'prompt': '固定拍摄，保持原地。'})
    with pytest.raises(ValueError):
        guide.bind_camera_guide(PROMPT.replace('<Picture 1>', '<Picture 2>'))
    with pytest.raises(ValueError):
        guide.bind_camera_guide(PROMPT+'\n<Video 1> already supplied')


def test_feature_defaults_off_and_does_not_change_request_or_plan(tmp_path):
    req = request()
    plan = {'subjects': [{'label': '<Subject 1>'}]}
    render, updated = guide.prepare(req, '固定拍摄，保持原地。', plan, tmp_path, tmp_path/'input')
    assert render is req and updated is plan


def test_explicit_text_only_experiment_cannot_silently_add_auxiliary_assets(tmp_path):
    enabled(tmp_path)
    req = request()
    plan = {'camera_guide_mode': 'text_only'}
    render, actual_plan = guide.prepare(req, '固定拍摄，保持原地。', plan, tmp_path, tmp_path/'input')
    assert render is req and actual_plan is plan and not render.reference_videos


def enabled(tmp_path):
    (tmp_path/'config').mkdir()
    (tmp_path/'config/camera-guide.json').write_text('{"enabled":true}', encoding='utf-8')


def test_existing_video_depth_audio_and_low_memory_vsa_paths_stay_unchanged(tmp_path):
    enabled(tmp_path)
    req = request()
    variants = [replace(req, reference_videos=('source.mp4',)),
                replace(req, reference_audios=('voice.wav',)),
                replace(req, depth_control=True, control_video='depth.mp4'),
                replace(req, memory_chunk_rows=2048), replace(req, reference_model='fl2va')]
    for variant in variants:
        render, _ = guide.prepare(variant, '固定拍摄，保持原地。', {}, tmp_path, tmp_path/'input')
        assert render is variant
    render, _ = guide.prepare(req, '固定拍摄，保持原地。', {}, tmp_path, tmp_path/'input',
                              acceleration_mode='vsa_4step')
    assert render is req


def test_image_path_cannot_escape_input_directory(tmp_path):
    enabled(tmp_path)
    input_dir = tmp_path/'input'
    input_dir.mkdir()
    outside = tmp_path/'outside.png'
    outside.write_bytes(b'not a reference image')
    with pytest.raises(ValueError, match='原图'):
        guide.prepare(replace(request(), reference_images=('../outside.png',)),
                      '固定拍摄，保持原地。', {}, tmp_path, input_dir)


def png():
    def chunk(kind, data):
        return struct.pack('>I', len(data))+kind+data+struct.pack('>I', zlib.crc32(kind+data))
    pixels = (b'\x00'+b'\x60\xa0\xd0'*16)*32
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR', struct.pack('>IIBBBBB', 16, 32, 8, 2, 0, 0, 0))
            +chunk(b'IDAT', zlib.compress(pixels))+chunk(b'IEND', b''))


@pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe')), reason='需要FFmpeg真实编码')
def test_real_encoding_cache_reuse_corruption_repair_and_original_assets_preserved(tmp_path):
    enabled(tmp_path)
    input_dir = tmp_path/'input'
    (input_dir/'h3_refs').mkdir(parents=True)
    (input_dir/'h3_refs/person.png').write_bytes(png())
    req = request()
    plan = {'subjects': [{'label': '<Subject 1>'}]}
    render, updated = guide.prepare(req, '固定拍摄，保持原地。', plan, tmp_path, input_dir)
    assert not req.reference_videos and 'camera_guide' not in plan
    assert render.seed == req.seed and render.steps == 8 and render.reference_images == req.reference_images
    metadata = updated['camera_guide']
    video = input_dir/metadata['video']
    probe = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries', 'stream=width,height,nb_frames,r_frame_rate',
        '-of', 'json', str(video)], text=True))['streams'][0]
    assert (probe['width'], probe['height'], int(probe['nb_frames']), probe['r_frame_rate']) == (352, 640, 48, '24/1')
    timestamp = video.stat().st_mtime_ns
    again, _ = guide.prepare(replace(req, seed=2), '固定拍摄，保持原地。', plan, tmp_path, input_dir)
    assert again.reference_videos == render.reference_videos and video.stat().st_mtime_ns == timestamp
    video.write_bytes(b'damaged cache')
    repaired, _ = guide.prepare(req, '固定拍摄，保持原地。', plan, tmp_path, input_dir)
    assert repaired.reference_videos == render.reference_videos and video.stat().st_size > 100
    graph = build_prompt(render, acceleration_mode='sage_attention', nsfw_enabled=False)
    assert graph['104']['inputs']['prompt'] == metadata['render_prompt']
    assert any(node['class_type'] == 'LoadVideo' for node in graph.values())


def test_new_module_is_required_by_future_linux_upgrades():
    from scripts.build_linux_update import REQUIRED
    assert 'app/camera_guide.py' in REQUIRED
    assert Path('app/camera_guide.py').is_file()


@pytest.mark.parametrize('brief', [
    '固定镜头，人物从左往右走到右侧停下，不要折返。',
    '固定机位，女演员从画面左侧经过中间走到画面右侧，不能来回走。',
    'Fixed camera, the woman walks from left to right and stops.',
])
def test_registered_motion_matches_only_the_requested_natural_direction(brief):
    assert guide.left_to_right_walk_requested(brief)


@pytest.mark.parametrize('brief', [
    '固定镜头，人物从右走到左。',
    '固定镜头，人物从左往右走一步。',
    '固定镜头，人物从左往右走六步。',
    '固定镜头，人物从左往右走十五步。',
    '固定镜头，人物前五秒从左往右走到右侧停下。',
    '固定镜头，人物从左往右走到75%的位置。',
    '固定镜头，人物快速从左往右走。',
    '固定镜头，人物从左往右走后折返。',
    '固定镜头，人物从左往右走且全程看向镜头。',
    'Fixed camera, she walks from left to right quickly.',
    'Fixed camera, she walks from left to right slowly.',
    'Fixed camera, she walks from left to right for one step.',
    'Fixed camera, she walks from left to right in two seconds.',
    'Fixed camera, she walks from left to right then returns.',
    'Fixed camera, she walks from left to right while facing the camera.',
    'Fixed camera, she walks from left to right with eye contact with the camera.',
    'Fixed camera, she walks from left to right and stops at x=0.7.',
])
def test_registered_motion_does_not_override_more_specific_instructions(brief):
    assert not guide.left_to_right_walk_requested(brief)


def test_motion_registration_requires_same_photo_duration_and_valid_content(tmp_path):
    import hashlib
    enabled(tmp_path)
    input_dir = tmp_path/'input'
    (input_dir/'h3_refs').mkdir(parents=True)
    image = input_dir/'h3_refs/person.png'
    image.write_bytes(png())
    video = input_dir/'h3_refs/motion.mp4'
    video.write_bytes(b'only a file-integrity fixture; codec is verified by real generation')
    entry = {'direction': 'left_to_right', 'image_sha256': hashlib.sha256(image.read_bytes()).hexdigest(),
             'video': 'h3_refs/motion.mp4', 'sha256': hashlib.sha256(video.read_bytes()).hexdigest(),
             'duration': 2, 'source_job': 'verified-source'}
    (tmp_path/'config/camera-guide.json').write_text(json.dumps({'enabled': True, 'motion_guides': [entry]}))
    brief = '固定镜头，人物从左往右走到右侧停下，不要折返。'
    req = request()
    render, plan = guide.prepare(req, brief, {}, tmp_path, input_dir)
    assert render.reference_videos == ('h3_refs/motion.mp4',)
    assert plan['camera_guide']['identity']['profile'] == guide.MOTION_PROFILE
    assert plan['camera_guide']['kind'] == 'motion_and_camera'
    assert render.steps == req.steps and render.seed == req.seed
    assert '<d>[Chinese]家里洗衣机该换了！</d>' in render.prompt
    assert 'complete left-to-right path' in render.prompt
    changed_duration = replace(req, duration=3)
    assert guide.prepare(changed_duration, brief, {}, tmp_path, input_dir)[0] is changed_duration
    image.write_bytes(png()+b'different photo')
    assert guide.prepare(req, brief, {}, tmp_path, input_dir)[0] is req
    image.write_bytes(png())
    video.write_bytes(b'corrupted')
    with pytest.raises(ValueError, match='校验失败'):
        guide.prepare(req, brief, {}, tmp_path, input_dir)


def test_explicit_appearance_or_scene_edit_is_not_overridden_by_rgb_guide(tmp_path):
    enabled(tmp_path)
    req = request()
    for brief in ['固定镜头，保持原地，把毛衣换成红色。', '固定拍摄，保持原地，更换背景。']:
        assert guide.prepare(req, brief, {}, tmp_path, tmp_path/'input')[0] is req


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='需要FFmpeg真实编码')
def test_job_submission_uses_render_guide_but_keeps_original_user_assets(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from app import config, jobs
    from app.job_store import JobStore
    enabled(tmp_path)
    input_dir = tmp_path/'input'
    (input_dir/'h3_refs').mkdir(parents=True)
    (input_dir/'h3_refs/person.png').write_bytes(png())
    monkeypatch.setattr(jobs, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(jobs, 'gpu_memory_total_gb', lambda: 96)
    monkeypatch.setattr(jobs, 'acceleration_mode', lambda: 'sage_attention')
    monkeypatch.setattr(jobs, 'nsfw_enabled', lambda: False)
    monkeypatch.setattr(config, 'COMFY_INPUT_DIR', input_dir)
    monkeypatch.setattr(config, 'OUTPUT_DIR', tmp_path/'outputs')
    store = JobStore(tmp_path/'jobs.sqlite3')
    manager = jobs.JobManager(store=store, migrate_legacy=False)
    submit = Mock()
    monkeypatch.setattr(manager._executor, 'submit', submit)
    try:
        job = manager.create({'mode': 'references', 'reference_images': ['h3_refs/person.png'],
                              'resolution': '0.6MP 9:16 - 608x1056', 'duration': 2, 'steps': 8,
                              'seed': 2302810001, 'prompt': PROMPT, 'user_brief': '固定拍摄，保持原地。'})
        graph = submit.call_args.args[2]
        assert any(node['class_type'] == 'LoadVideo' for node in graph.values())
        assert '<Video 1>' in graph['104']['inputs']['prompt']
        assert job.prompt == PROMPT and job.reference_videos == ()
        assert job.seed == 2302810001 and job.steps == 8
        stored = store.get(job.id)
        assert stored['prompt_plan']['camera_guide']['render_prompt'] == graph['104']['inputs']['prompt']
    finally:
        manager._executor.shutdown(wait=False, cancel_futures=True)
