"""源视频的静止机位不应被通用创作导演规则误判并改写成自由生成。"""

import json

import pytest

from app.prompt_optimizer import optimize_prompt

PROMPT = '''subject_definitions:
<Subject 1> is the pair of real white ducks whose appearance comes from <Picture 1>.
<Video 1> is the source video to edit.
summary:
[video editing] The target video is an edited version of <Video 1>, replacing its cartoon ducks with <Subject 1>.
retention_analysis:
<Subject 1>: attribute_transfer — use real white feathers and natural duck proportions from <Picture 1>.
<Video 1>: partially_preserved — keep the sofa scene and source framing.
detailed_description:
[Shot 1] <Subject 1> sits on the source sofa; then the left duck turns toward the right duck, and finally both settle. The camera follows the source fixed camera.
overall_soundscape:
Quiet room ambience.
non_diegetic_music:
N/A'''


def request(source_edit=True):
    video = {'id': 'video', 'tag': '<Video 1>', 'kind': 'Video', 'name': 'source.mp4'}
    if source_edit:
        video['role'] = 'edit_source'
    return {'mode': 'references', 'prompt': '将卡通鸭子换成真实白鸭，保留原片镜头与沙发场景。',
            'duration': 4, 'assets': '<Video 1> source.mp4\n<Picture 1> duck.png',
            'manifest': [video, {'id': 'duck', 'tag': '<Picture 1>', 'kind': 'Picture', 'name': 'duck.png'}]}


def plan():
    return {'asset_roles': [
        {'tag': '<Video 1>', 'role': 'edit_source', 'observed': 'two cartoon ducks on sofa', 'target_use': 'preserve sofa and camera'},
        {'tag': '<Picture 1>', 'role': 'identity', 'observed': 'one white duck', 'target_use': 'real duck appearance'}],
        'subjects': [{'label': '<Subject 1>', 'sources': ['<Picture 1>'], 'identity': 'two real white ducks'}],
        'task_types': ['video editing'], 'story_goal': 'replace cartoon ducks with real ducks',
        'shot_plan': [{'start_seconds': 0, 'action': 'two ducks turn on the sofa'}]}


@pytest.mark.parametrize('source_edit', [False, True])
def test_source_edit_allows_source_fixed_camera_without_breaking_creation_rules(source_edit):
    stages = []

    def complete(stage, body, _multimodal):
        stages.append(stage)
        if stage == 'planning':
            if source_edit:
                system = body['messages'][0]['content']
                assert '"motion_policy":"preserve_source"' in system
                assert '"shot_plan":' not in system
            return json.dumps(plan())
        if source_edit and stage == 'generate':
            assert '原片静止机位合法' in body['messages'][0]['content']
        return PROMPT

    result = optimize_prompt(request(source_edit), complete)
    if source_edit:
        assert stages == ['planning', 'generate']
        assert result['prompt'] == PROMPT
        assert not result['plan'].get('prompt_fallback')
        assert result['plan']['shot_plan'] == []
        assert result['plan']['motion_policy'] == 'preserve_source'
    else:
        assert stages == ['planning', 'generate', 'prompt-repair']
        assert result['plan']['prompt_fallback'] is True


def test_source_edit_fallback_still_defines_source_and_edit_relationship():
    result = optimize_prompt(request(), lambda stage, *_: json.dumps(plan()) if stage == 'planning' else 'invalid')
    assert result['plan']['prompt_fallback'] is True
    assert 'The target video is an edited version of <Video 1>' in result['prompt']
    assert '<Video 1> is the source video to edit' in result['prompt']
    assert '<Video 1>: partially_preserved' in result['prompt']
    assert 'one motivated smooth movement' not in result['prompt']
