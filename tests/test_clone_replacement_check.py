"""人物替换事故回归：语义修复、逐帧检查及任务成功/超分边界。"""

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
from app.clone_result_check import verify_replacement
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
    assert calls == ['planning', 'generate', 'prompt-repair']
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
def test_server_submission_and_retry_cannot_skip_preservation_check(case, bad):
    manager, req = case
    req['prompt'] = compile_material_template(req, [])['prompt']
    if bad:
        req['prompt'] = req['prompt'].replace('partially_preserved', 'fully_preserved')
        manager.tasks['c'*32] = {'id':'c'*32,'kind':'generate','status':'done','request':copy.deepcopy(req)}
        with patch.object(manager.executor,'submit') as submit:
            with pytest.raises(ValueError,match='partially_preserved'):
                manager.submit('generate',req)
            with pytest.raises(ValueError,match='partially_preserved'):
                manager.submit('generate',{'retry_of':'c'*32})
            submit.assert_not_called()
    else:
        manager.validate_generation(req)


PROVIDER = {'id':'test','name':'Test','defaultModel':'vision','encryptedKey':''}


@pytest.mark.parametrize('status', ['pass','fail','uncertain','missing','wrong_time','nan','invalid'])
def test_visual_checker_requires_complete_explicit_positive_evidence(case, status):
    manager, req = case
    frames = [{'time':t,'status':'pass','evidence':'目标五官与辫子一致，源演员已替换'} for t in (0,.975,1.95,2.925,3.9)]
    if status in {'fail','uncertain'}:
        frames[2]['status'] = status
    elif status == 'missing':
        frames.pop()
    elif status == 'wrong_time':
        frames[1]['time'] = 123
    elif status == 'nan':
        frames[1]['time'] = float('nan')
    raw = 'invalid' if status == 'invalid' else json.dumps({'frames':frames})
    complete = Mock(return_value=raw)
    with patch('app.clone_result_check.prompt_optimizer.load_assistant_providers',return_value=[PROVIDER]), \
         patch('app.clone_result_check.prompt_optimizer._decrypt_assistant_key',return_value=''), \
         patch('app.clone_result_check.prompt_optimizer._provider_completion',return_value=complete), \
         patch('app.clone_result_check.video_frame',return_value='data:image/jpeg;base64,AAA') as frame:
        if status in {'missing','wrong_time','nan','invalid'}:
            with pytest.raises(ValueError,match='未返回完整'):
                verify_replacement(manager,req,'source.mp4','candidate.mp4',4)
        else:
            result = verify_replacement(manager,req,'source.mp4','candidate.mp4',4)
            assert result['status'] == ('passed' if status == 'pass' else 'rejected')
        assert frame.call_count == 10
        assert frame.call_args_list[0].args == ('source.mp4',0)
        content = complete.call_args.args[1]['messages'][1]['content']
        assert sum(item['type']=='image_url' for item in content) == 11


@pytest.mark.parametrize('verdict', ['passed', 'rejected', 'unavailable'])
def test_real_clone_pipeline_checks_before_upscale_and_done(case, tmp_path, verdict):
    manager, req = case
    req['prompt'] = compile_material_template(req, [])['prompt']
    commands = []

    def command(_id, args, _env=None):
        commands.append(args)
        target = Path(args[-1])
        if target.suffix == '.mp4':
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(b'generated')
        return {}

    report = {'status':verdict,'frames':[{'status':'fail','evidence':'仍然是原演员'}]}
    with patch.object(manager.executor,'submit'), patch.object(manager,'run_command',side_effect=command), \
         patch.object(manager,'gpu_work',side_effect=lambda _id, callback: callback()), \
         patch('app.clone_center.COMFY_INPUT_DIR',tmp_path/'input'), \
         patch('app.clone_center.WEB_OUTPUT_DIR',tmp_path/'web'), \
         patch('app.clone_center.prepare_auxiliary'), patch('app.clone_center.LOGGER.exception'), \
         patch('app.clone_center.load_upscale_settings',return_value={'engine':'realesrgan'}), \
         patch('app.clone_result_check.verify_replacement',return_value=report,
               side_effect=RuntimeError('接口不可用') if verdict=='unavailable' else None) as verify:
        task = manager.submit('generate',req)
        manager.run(task['id'])
        current = manager.get(task['id'])
        verify.assert_called_once()
        assert current['result_check']['status'] == ('unverified' if verdict=='unavailable' else verdict)
        assert (manager.folder(task['id'])/'result-check.json').is_file()
        upscale = [args for args in commands if 'upscale' in args]
        if verdict == 'passed':
            assert current['status'] == 'done'
            assert upscale
        else:
            assert current['status'] == 'error'
            assert '核验未通过' in current['error']
            assert not upscale
            assert 'result' not in current
            assert Path(tmp_path/'web'/Path(current['result_check']['candidate_video']).name).is_file()


def test_missing_reviewer_cannot_approve_candidate(case):
    manager, req = case
    with patch('app.clone_result_check.prompt_optimizer.load_assistant_providers',return_value=[]), \
         pytest.raises(ValueError,match='可用的视觉 AI 助手'):
        verify_replacement(manager,req,'source','result',4)
