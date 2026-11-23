import json
from pathlib import Path

import pytest

from app import prompt_intent as intent
from app import prompt_optimizer as optimizer


@pytest.mark.parametrize('brief',['固定拍摄，轻微手势','固定机位','镜头不动','locked-off camera','fixed camera'])
def test_fixed_phrases_lock_camera_and_single_shot(brief):
    assert intent.static_requested(brief)
    assert intent.single_requested(brief)
    assert intent.issues('[Shot 1] A fixed camera holds the framing, no pan or zoom.',brief)==[]
    assert intent.issues('[Shot 1] Fixed camera. [Shot 2] At 00:03.000, closeup.',brief)
    assert intent.issues('[Shot 1] The camera pans toward the product.',brief)


def test_negated_static_and_explicit_cuts_remain_user_choices():
    assert not intent.static_requested('不要固定拍摄，镜头前推')
    assert not intent.static_requested('not a static shot, camera tracks the actor')
    assert not intent.single_requested('不要一镜到底，切到特写')
    assert not intent.single_requested('固定机位，两个镜头，3秒切到特写')
    assert intent.issues('[Shot 1] Fixed camera. [Shot 2] At 00:03.000, fixed camera closeup.',
                         '固定机位，两个镜头，3秒切到特写')==[]
    assert not intent.single_requested('固定机位，保留源视频原切镜',source_edit=True)
    assert intent.single_requested('固定机位，不切换镜头')
    assert not intent.static_requested('先固定机位，3秒后镜头推进')
    assert not intent.static_requested('Fixed camera initially, then the camera pans right')


def test_unspecified_camera_allows_creative_choices_and_empty_brief_allows_multiple_shots():
    assert intent.issues('[Shot 1] Static camera. [Shot 2] At 00:03.000, the camera pans.', '一只猫在窗边') == []
    assert intent.issues('[Shot 1] Static camera. [Shot 2] At 00:03.000, the camera pans.', '') == []
    assert '自由创作' in optimizer._duration_directing_plan(15,1,'')
    assert '未提供图片' in optimizer._duration_directing_plan(15,0,'猫走路')
    assert '多张图片' not in optimizer._duration_directing_plan(15,0,'猫走路')


def test_dialogue_and_negative_output_are_not_camera_movement():
    brief='固定拍摄，微表情'
    assert intent.issues('[Shot 1] Static camera, no cut to a closeup, no camera pans. '
                         'She says <d>[English] The camera pans.</d>',brief)==[]


def test_fixed_direction_uses_visible_anchors_without_freezing_or_changing_reference_role():
    direction = intent.policy()['static_direction']
    assert direction in intent.rules('固定机位，轻微手势')
    assert direction not in intent.rules('先固定机位，3秒后镜头推进')
    assert direction not in intent.rules('女演员介绍商品')
    for requirement in ['rigid tripod', '场景锚点', '位置和大小', '图片只作身份参考时不得锁定照片环境',
                        '不把普通参考图伪写成实际首帧', '不能用静帧', '对白逐字不变']:
        assert requirement in direction


def test_fixed_rules_are_sent_without_post_generation_quality_gate():
    request={'mode':'keyframes','duration':15,'prompt':'固定拍摄，女演员有轻微肢体动作。',
             'manifest':[{'tag':'<Picture 1>','kind':'Picture','role':'first_frame'}],'text_only':True}
    plan={'asset_roles':[{'tag':'<Picture 1>'}],'subjects':[{'label':'<Subject 1>','sources':['<Picture 1>']}],
          'shot_plan':[{'start_seconds':0,'action':'微表情'}]}
    valid='For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n'
    valid+='integrated_multimodal_description:\n[Shot 1] <Subject 1> looks at the lens, static camera and no cuts, with a slight hand gesture.\noverall_soundscape:\nQuiet room.\nnon_diegetic_music:\nN/A'
    invalid=valid.replace('static camera and no cuts','the camera pans')
    calls=[]
    def complete(stage,body,multi):
        calls.append(stage)
        assert '用户原文是最高约束' in body['messages'][0]['content']
        assert intent.policy()['static_direction'] in body['messages'][0]['content']
        assert 'data:image' not in json.dumps(body)
        return json.dumps(plan) if stage=='planning' else invalid if stage=='generate' else valid
    result=optimizer.optimize_prompt(request,complete)
    assert calls==['planning','generate']
    assert result['prompt']==optimizer._normalize_model_prompt(invalid,request)
    assert not result['plan'].get('prompt_fallback')
    assert optimizer.optimize_prompt(request,lambda stage,*_:json.dumps(plan) if stage=='planning' else invalid)['prompt']


def test_planning_cannot_insert_cuts_to_fill_long_duration():
    req={'mode':'keyframes','duration':15,'prompt':'固定拍摄','manifest':[{'kind':'Picture','tag':'<Picture 1>'}]}
    plan={'asset_roles':[{'tag':'<Picture 1>'}],'subjects':[],
          'shot_plan':[{'start_seconds':0,'action':'讲话'},{'start_seconds':8,'action':'产品特写'}]}
    with pytest.raises(ValueError,match='连续单镜头'):
        optimizer._parse_reference_plan(json.dumps(plan),req)
    for count in [0,1,3]:
        rule=optimizer._duration_directing_plan(15,count,'固定拍摄')
        assert '只允许一个连续镜头' in rule
        assert '最多三个镜头' not in rule


def test_rule_file_is_required_in_linux_release():
    from scripts.build_linux_update import REQUIRED
    assert {'app/prompt_intent.py','app/prompt_rules/user-intent.json'}<=REQUIRED
    rust=Path('desktop-workbench/src-tauri/src/assistant.rs').read_text(encoding='utf-8')
    assert 'include_str!("../../../app/prompt_rules/user-intent.json")' in rust


def walking_request(brief='固定机位，演员从画面左侧自然走到右侧后停住。'):
    return {'mode': 'references', 'duration': 15, 'prompt': brief, 'text_only': True,
            'manifest': [{'kind': 'Picture', 'tag': '<Picture 1>', 'role': 'visual_reference'}]}


@pytest.mark.parametrize('brief', [
    '固定机位，演员从画面左侧自然走到右侧后停住。',
    'Static camera, the woman walks from screen-left to screen-right.',
    'Fixed camera, she walks from the left side to the right side.',
])
def test_compact_walk_selects_only_explicit_forward_route(brief):
    assert intent.compact_walking_request(walking_request(brief))


@pytest.mark.parametrize('brief', [
    '固定机位，演员用左右脚交替迈步从右侧走到左侧。',
    '固定机位，演员用左右脚原地踏步。',
    '固定机位，演员不要从左走到右。',
    '固定机位，推着车从左走到右。',
    '先固定机位，3秒后镜头推进，演员从左走到右。',
    '固定机位，两个镜头，演员从左走到右。',
])
def test_compact_walk_does_not_reverse_or_simplify_other_requests(brief):
    assert not intent.compact_walking_request(walking_request(brief))


def test_compact_walk_does_not_replace_keyframes_multi_assets_or_other_durations():
    request = walking_request()
    for changed in [{'mode': 'keyframes'}, {'duration': 10},
                    {'manifest': [{'kind': 'Picture', 'role': 'first_frame'}]},
                    {'manifest': [*request['manifest'], {'kind': 'Video', 'tag': '<Video 1>', 'role': 'edit_source'}]}]:
        assert not intent.compact_walking_request({**request, **changed})


@pytest.mark.parametrize('phrase', ['固定镜头', '固定拍摄', '固定机位', '镜头不动', '定机位'])
def test_unrestricted_stationary_requests_use_general_camera_rules(phrase):
    request = walking_request(phrase+'，演员保持原地，用口型与小手势讲解。')
    assert intent.compact_camera_task(request) is None
    assert intent.policy()['static_direction'] in intent.rules(request['prompt'])
    assert not intent.compact_stationary_request(walking_request(phrase+'，演员保持原地转身。'))


def test_walk_uses_general_guide_without_experimental_action_templates():
    request = walking_request()
    plan = {'asset_roles': [{'tag': '<Picture 1>'}],
            'subjects': [{'label': '<Subject 1>', 'sources': ['<Picture 1>']}],
            'shot_plan': [{'start_seconds': 0, 'action': '自然走到右侧后停住'}]}
    valid = ('subject_definitions:\n<Subject 1> is the woman from <Picture 1>.\n'
             'summary:\n[reference generation] One continuous static-camera walk.\n'
             'retention_analysis:\n<Subject 1>: fully_preserved - appearance.\n'
             'detailed_description:\n[Shot 1] Static camera. <Subject 1> walks from left to right, '
             'then stops there. The window stays in place.\n'
             'overall_soundscape:\nQuiet footsteps.\nnon_diegetic_music:\nN/A')
    invalid = valid.replace('Static camera.', 'The camera pans right.')
    calls = []
    def complete(stage, body, multimodal):
        calls.append(stage)
        system = body['messages'][0]['content']
        assert intent.policy()['static_direction'] in system
        if stage != 'planning':
            assert (optimizer.PROMPT_DIR/'ref-cn.txt').read_text(encoding='utf-8') in system
            assert intent.policy()['walking_ref_guide'] not in system
        return json.dumps(plan) if stage == 'planning' else invalid if stage == 'generate' else valid
    result = optimizer.optimize_prompt(request, complete)
    assert calls == ['planning', 'generate']
    assert result['prompt'] == invalid
    assert not result['plan'].get('prompt_fallback')
    assert not intent.compact_camera_issues(valid+'\n<d>[English] No pan or zoom.</d>')
    long = valid.replace('The window stays in place.', 'word '*181)
    assert any('180' in message for message in intent.compact_camera_issues(long))
