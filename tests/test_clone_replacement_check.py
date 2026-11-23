"""人物替换绑定、源动作保留及生成结果直接交付回归。"""

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from app.clone_center import CloneManager
from app.clone_edit_contract import replacement_contract, replacement_prompt_issues
from app.clone_materials import compile_material_template
from app.prompt_optimizer import optimize_prompt
from tests.test_clone_edit_optimizer import PROMPT, plan
from tests.test_clone_edit_optimizer import request as optimizer_request

BRIEF = '将<Video 1> 里面的人物更换为<Picture 1> '


@pytest.mark.parametrize('brief,whole', [
    (BRIEF, True), ('将视频1里面的人物更换为图片1', True),
    ('用 <Picture 1> 替换 <Video 1> 中的人物，保留源服装。', True),
    ('Replace the woman in <Video 1> with <Picture 1>.', True),
    ('只换脸，将 <Video 1> 人物替换为 <Picture 1>', False),
    ('将 <Video 1> 中的鸭子换成 <Picture 1>', False),
    ('将 <Video 1> 人物的衣服换成 <Picture 1>，不换脸。', False),
    ('将 <Video 1> 人物更换为 <Picture 1>，不要只换脸。', True),
    ('将 <Video 1> 中穿银色上装的舞者替换为 <Picture 1> 中的男人。', True),
    ('将视频1里面的舞者改为图片1的人物', True),
    ('Replace the dancer in <Video 1> with <Picture 1>.', True),
    ('将 <Video 1> 中舞者的衣服替换为 <Picture 1> 的服装。', False),
    ('Replace the dancer\'s outfit in <Video 1> with <Picture 1>.', False),
])
def test_explicit_bindings_and_scope(brief, whole):
    contract = replacement_contract({'user_prompt': brief, 'prompt': 'compiled'})
    assert contract['pictures'] == ['<Picture 1>']
    assert contract['source'] == '<Video 1>'
    assert contract['whole_person'] is whole
    assert '<<' not in contract['instruction']


@pytest.mark.parametrize('brief', ['不要替换 <Video 1> 中的人物为 <Picture 1>',
    '保持 <Video 1> 构图并参考 <Picture 1> 色调', PROMPT])
def test_no_invented_replacement(brief):
    assert replacement_contract({'prompt': brief}) is None


def test_assistant_repairs_original_preservation_conflict_and_receives_user_intent():
    req = optimizer_request()
    req['prompt'] = BRIEF
    bad = PROMPT.replace('<Video 1>: partially_preserved', '<Video 1> (composition): fully_preserved')
    bad = bad.replace('is the pair of real white ducks', 'is only her facial identity and hairstyle')
    calls = []

    def complete(stage, body, _multimodal):
        calls.append(stage)
        if stage == 'planning':
            assert '不是仅换脸' in body['messages'][0]['content']
            return json.dumps(plan())
        if stage == 'prompt-repair':
            assert BRIEF.strip() in body['messages'][1]['content']
            assert 'partially_preserved' in body['messages'][1]['content']
            return PROMPT
        return bad

    result = optimize_prompt(req, complete)
    assert calls == ['planning', 'generate']
    assert not result['plan'].get('prompt_fallback')
    assert replacement_prompt_issues(bad, replacement_contract({'prompt': BRIEF}))


@pytest.fixture
def case(tmp_path):
    jobs = Mock()
    jobs.create.return_value = SimpleNamespace(id='h3-job')
    jobs.get.return_value = SimpleNamespace(status='done', output='/outputs/raw.mp4', progress=100,
                                           message='done', sampling_timing=None)
    manager = CloneManager(jobs, lambda x: x, root=tmp_path/'tasks')
    source, picture = 'a'*32, 'b'*32
    for aid, kind, filename in ((source,'video','source.mp4'), (picture,'image','image.png')):
        folder = manager.folder(aid)
        folder.mkdir()
        meta = {'id':aid,'kind':kind,'file':filename,'name':filename}
        if kind == 'video':
            meta.update(duration=6,width=512,height=384,rotation=0)
            (folder/filename).write_bytes(b'video')
        else:
            Image.new('RGB',(32,32),'blue').save(folder/filename)
        (folder/'asset.json').write_text(json.dumps(meta),encoding='utf-8')
    req = {'input_mode':'materials','reference_mode':'prompt_video','source_id':source,
           'start':1,'end':5,'reference_images':[picture],'prompt':BRIEF,'user_prompt':BRIEF,
           'upscale':True,'steps':20,'resolution':'0.2MP 4:3 - 512x384'}
    yield manager, req
    manager.executor.shutdown(wait=True,cancel_futures=True)


@pytest.mark.parametrize('bad', [False, True])
def test_server_submission_and_retry_do_not_quality_check_prompt(case, bad):
    manager, req = case
    req['prompt'] = compile_material_template(req, [])['prompt']
    if bad:
        req['prompt'] = req['prompt'].replace('partially_preserved', 'fully_preserved')
        manager.tasks['c'*32] = {'id':'c'*32,'kind':'generate','status':'done','request':copy.deepcopy(req)}
        with patch.object(manager.executor,'submit') as submit:
            manager.submit('generate',req)
            manager.submit('generate',{'retry_of':'c'*32})
            assert submit.call_count == 2
    else:
        manager.validate_generation(req)


@pytest.mark.parametrize('upscale', [False, True])
def test_clone_delivers_generated_result_without_visual_review(case, tmp_path, upscale):
    manager, req = case
    req['prompt'] = compile_material_template(req, [])['prompt']
    req['upscale'] = upscale
    commands = []

    def command(_id, args, _env=None):
        commands.append(args)
        target = Path(args[-1])
        if target.suffix == '.mp4':
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'generated')
        return {}

    with patch.object(manager.executor, 'submit'), patch.object(manager, 'run_command', side_effect=command), \
         patch.object(manager, 'gpu_work', side_effect=lambda _id, callback: callback()), \
         patch('app.clone_center.COMFY_INPUT_DIR', tmp_path/'input'), \
         patch('app.clone_center.WEB_OUTPUT_DIR', tmp_path/'web'), \
         patch('app.clone_center.prepare_auxiliary'), \
         patch('app.clone_center.load_upscale_settings', return_value={'engine': 'realesrgan'}), \
         patch('app.prompt_optimizer._provider_completion') as reviewer:
        task = manager.submit('generate', req)
        manager.run(task['id'])
        current = manager.get(task['id'])
        assert current['status'] == 'done', current.get('error')
        assert current['result']['raw_h3_video'] == '/outputs/raw.mp4'
        assert current['result']['video']
        assert bool([args for args in commands if 'upscale' in args]) is upscale
        assert 'result_check' not in current
        reviewer.assert_not_called()
