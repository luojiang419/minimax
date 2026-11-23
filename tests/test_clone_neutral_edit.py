"""小鸡换白鸭事故回归：旧轻量入口不能凭空加入人物外观与道具。"""

import pytest

from app.clone_prompt_compiler import compile_lightweight_prompt
from app.clone_supplement import split_prompt


def test_duck_replacement_has_only_actual_references_and_neutral_subjects():
    instruction = '将画面里的两只小鸡换成图片里的两只鸭子'
    people = [{'track_id': 1, 'position': 'left', 'images': ['duck-left.png']},
              {'track_id': 2, 'position': 'right', 'images': ['duck-right.png']}]
    result = compile_lightweight_prompt(people, 13.302993, {'text': instruction, 'target': {'kind': 'all'}})
    prompt = result['prompt']
    assert result['schema'] == 'clone.lightweight-prompt/v2'
    assert len(split_prompt(prompt)) == 6
    assert prompt.count(instruction) == 1
    assert 'User instruction for the assigned target subjects and scene' in prompt
    assert [item['path'] for item in result['references']] == ['duck-left.png', 'duck-right.png']
    assert [item['pictures'] for item in result['subjects']] == [['<Picture 1>'], ['<Picture 2>']]
    assert '<Picture 3>' not in prompt
    assert 'screen left' in prompt and 'screen right' in prompt
    for unsupported in ['person', 'garment', 'clothing', 'hair', 'face', 'collar', 'sleeve',
                        'sunglasses', 'hat', 'microphone', 'photorealistic']:
        assert unsupported not in prompt.lower()
    assert 'source visual style' in prompt
    assert 'Reference pictures supply target appearance only, never an opening or closing frame' in prompt
    assert 'Keep the source background and the style of unchanged content throughout, including the final frame' in prompt


def test_cartoon_to_real_ducks_overrides_only_replacement_rendering_style():
    instruction = '将两只卡通鸭子替换为图片里的两只真实白鸭'
    result = compile_lightweight_prompt([{'position': 'center', 'images': ['duck.png']}], 4,
        {'text': instruction, 'target': {'kind': 'all'}})
    assert result['prompt'].count(instruction) == 1
    assert 'source visual style for unchanged content' in result['prompt']
    assert 'replacement subjects use the rendering style explicitly requested by the user' in result['prompt']
    assert 'video in the source visual style' not in result['prompt']


def test_explicit_subject_and_appearance_changes_still_take_priority():
    result = compile_lightweight_prompt([{'position': 'center', 'images': ['front.png', 'side.png']}], 4,
        {'text': '将外套改为蓝色，保留墨镜', 'target': {'kind': 'subject', 'subject_index': 1}})
    assert 'User instruction for <Subject 1>' in result['prompt']
    assert '将外套改为蓝色，保留墨镜' in result['prompt']
    assert len(result['subjects']) == 1
    assert result['subjects'][0]['pictures'] == ['<Picture 1>', '<Picture 2>']


@pytest.mark.parametrize('duration,images', [(float('nan'), ['duck']), (16, ['duck']), (4, []), (4, ['duck'] * 10)])
def test_neutral_compiler_keeps_duration_and_material_limits(duration, images):
    with pytest.raises(ValueError):
        compile_lightweight_prompt([{'position': 'center', 'images': images}], duration)
