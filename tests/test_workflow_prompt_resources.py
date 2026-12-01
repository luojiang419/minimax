"""配套技巧版本、工作流切换、格式适配与原始资源完整性。"""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from app import prompt_optimizer
from app import workflow_prompt_resources as resources
from app.moody_video import build, build_linux, parameters
from app.workflow_wildcards import expand

ROOT = Path(__file__).resolve().parents[1]


def test_all_bundled_skills_and_original_workflows_match_source_hashes():
    skills = resources.catalog(ROOT)
    assert set(skills) == {'skill-krea', 'skill-h3', 'skill-moss'}
    for id, spec in skills.items():
        value = resources.resource_content(id, ROOT)
        assert hashlib.sha256(value['text'].encode('utf-8')).hexdigest() == spec['sha256']
    originals = json.loads((ROOT / resources.DIRECTORY / 'originals/manifest.json').read_text(encoding='utf-8'))
    assert len(originals) == 11
    for id in originals:
        graph = json.loads(resources.resource_content(id, ROOT)['text'])
        assert graph['nodes'] and graph['links']


def test_corrupt_or_missing_guide_never_uses_official_fallback(tmp_path):
    import shutil
    shutil.copytree(ROOT / resources.DIRECTORY, tmp_path / resources.DIRECTORY)
    workflow = {'id': 'fixture', 'family': 'Krea2', 'recipe': 'krea'}
    path = tmp_path / resources.DIRECTORY / resources.catalog()['skill-krea']['filename']
    path.write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='校验失败'):
        resources.profile(workflow, tmp_path)
    path.unlink()
    with pytest.raises(ValueError, match='缺失'):
        resources.profile(workflow, tmp_path)


def test_workflow_override_changes_guide_and_rejects_stale_client(tmp_path):
    import shutil
    from app.external_models import atomic_json
    shutil.copytree(ROOT / resources.DIRECTORY, tmp_path / resources.DIRECTORY)
    atomic_json(tmp_path / 'scripts/workflow-model-catalog.json', {'resources': [], 'presets': [
        {'id': 'video', 'type': '视频', 'family': 'H3', 'prompt_skill': 'skill-h3'}]})
    atomic_json(tmp_path / 'config/workflow-center.json', {'defaults': {}, 'workflows': [], 'resources': {},
        'settings': {}, 'workflow_overrides': {'video': {'prompt_skill': ''}}})
    assert resources.for_request({'workflow_id': 'video'}, root=tmp_path) is None
    with pytest.raises(ValueError, match='已变化'):
        resources.for_request({'workflowId': 'video', 'workflowSkillId': 'skill-h3'}, root=tmp_path)


def test_h3_uses_full_author_guide_and_correct_encoder_contract():
    bodies = []
    def complete(stage, body, _multimodal):
        bodies.append(body)
        return ('integrated_multimodal_description:\n[Shot 1] A blue cup sits on a wooden table in daylight. '
                'A static locked-off camera maintains fixed framing throughout.\n'
                'overall_soundscape:\nQuiet room tone.\nnon_diegetic_music:\nN/A')
    result = prompt_optimizer.optimize_prompt({'workflow_id': 'mystic-fl-flow', 'mode': 'keyframes',
        'prompt': '固定机位，一只蓝色茶杯放在桌上。', 'duration': 2}, complete)
    system = bodies[0]['messages'][0]['content']
    original = resources.resource_content('skill-h3')['text']
    assert original in system
    assert '不得向基础编码器输出 subject_definitions' in system
    assert result['plan']['workflow_prompt']['id'] == 'skill-h3'
    assert 'text' not in result['plan']['workflow_prompt']


def test_skill_family_is_enforced_and_explicit_default_stays_official():
    with pytest.raises(ValueError, match='架构不兼容'):
        resources.profile({'family': 'Krea2', 'prompt_skill': 'skill-moss'})
    assert resources.profile({'family': 'H3', 'id': 'h3-default'}) is None
    assert resources.profile({'family': 'Krea2', 'recipe': 'krea-v5'})['id'] == 'skill-krea'
    assert resources.profile({'family': 'Krea2', 'recipe': 'krea', 'prompt_skill': ''}) is None


def test_krea_character_paragraphs_survive_transport():
    from app.image_prompt_optimizer import parse_result
    prompt = 'A documentary photograph.\n\nOn the left, a woman holds a cup.\n\nOn the right, a man holds a cup.'
    context = {'wh_ratio': '4:5', 'input_image_count': 0, 'protected_text': [], 'workflow_prompt': {'id': 'skill-krea'}}
    assert parse_result(json.dumps({'rewritten_prompt': prompt, 'wh_ratio': '4:5'}), context)['rewritten_prompt'] == prompt


def test_wildcards_are_deterministic_frozen_and_reject_unknown_files():
    first, plan = expand('a __colors__ cup, <wildcard:cameraangles>', seed=42)
    assert expand('a __colors__ cup, <wildcard:cameraangles>', seed=42) == (first, plan)
    assert len(plan) == 2 and all(len(row['sha256']) == 64 for row in plan)
    with pytest.raises(ValueError, match='尚未集成'):
        expand('__unknown_heel_pack__')


def test_moody_uses_original_lanczos_rife_speed_chain():
    original = json.loads((ROOT / 'app/workflow_templates/moody-fps.json').read_text(encoding='utf-8'))
    saved = copy.deepcopy(original)
    graph = build(ROOT, 'source.mp4', 'external/model/rife49.pth', parameters({'scale': 2, 'multiplier': 4, 'speed': 1.5}), 'fixture')
    assert graph['2']['class_type'] == 'MiniMaxLocalRIFE'
    assert graph['2']['inputs']['frames'] == ['42', 0]
    assert graph['42']['inputs']['image'] == ['4', 0]
    assert graph['60']['inputs']['b'] == ['62', 0]
    assert graph['62']['inputs']['value'] == 1.5
    assert graph['10']['inputs']['value'] == 4
    assert original == saved


@pytest.mark.parametrize('value', [{'scale': float('nan')}, {'multiplier': 2.5}, {'speed': 0}, {'scale': True}])
def test_moody_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        parameters(value)


def test_slop_preserves_director_encoder_and_author_sampling():
    from app.favorite_director import adapt
    from app.h3_workflow import H3Request, build_prompt
    req = H3Request(mode='keyframes', prompt='A blue cup on a table.', duration=2, steps=25, seed=1, resolution='0.2MP 16:9 - 608x352')
    graph = adapt(build_prompt(req, acceleration_mode='standard', nsfw_enabled=False), req)
    assert graph['104']['class_type'] == 'MiniMaxH3DirectorGuide'
    assert graph['director']['inputs']['mode'] == 'T2VA'
    assert graph['director']['inputs']['external_prompt_overwrite'] == req.prompt
    assert graph['author_sigma']['inputs']['shift_video'] == 12
    assert graph['author_sigma']['inputs']['shift_audio'] == 3
    assert graph['16']['inputs']['model'] == ['author_ffn', 0]
    assert graph['9']['inputs']['steps'] == 25
    assert graph['9']['inputs']['scheduler'] == 'simple'
    assert graph['17']['inputs']['sampler_name'] == 'res_multistep'
    assert '503' not in graph and '504' not in graph


def test_linux_moody_uses_one_cuda_node_for_resize_and_interpolation():
    values = parameters({'scale': 1.5, 'multiplier': 2, 'speed': 1.25})
    graph = build_linux(ROOT, 'source.mp4', Path('/models/rife49.pth'), values, 'MoodyFPS/task')
    assert graph['2'] == {'class_type': 'MiniMaxMoodyGPU', 'inputs': {
        'frames': ['4', 0], 'model_path': str(Path('/models/rife49.pth')),
        'scale': 1.5, 'multiplier': ['10', 0],
    }}
    assert '42' not in graph
    assert graph['3']['inputs']['images'] == ['2', 0]
    assert graph['62']['inputs']['value'] == 1.25
