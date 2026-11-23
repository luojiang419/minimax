"""统一素材无分类、可选助手、原文保留及实际 H3 提交边界。"""

import copy
import itertools
import json
import shutil
import threading
import time
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.clone_center import CloneManager, install_routes
from app.clone_materials import (
    _assistant_visuals,
    compile_material_prompt,
    validate_material_request,
)
from app.clone_supplement import split_prompt


@pytest.fixture
def material_case(tmp_path):
    manager = CloneManager(Mock(), lambda request: request, root=tmp_path)
    source = 'a' * 32
    image_ids = ['b' * 32, 'c' * 32]
    for aid, kind, filename in [(source, 'video', 'source.mp4'), *[(aid, 'image', f'{index}.png') for index, aid in enumerate(image_ids)]]:
        folder = manager.folder(aid)
        folder.mkdir()
        metadata = {'id': aid, 'kind': kind, 'name': filename, 'file': filename}
        if kind == 'video':
            metadata.update(duration=6, width=512, height=384, rotation=0)
            (folder / filename).write_bytes(b'video')
        else:
            Image.new('RGB', (32, 32), 'white').save(folder / filename)
        (folder / 'asset.json').write_text(json.dumps(metadata), encoding='utf-8')
    request = {'input_mode': 'materials', 'reference_mode': 'prompt_video', 'source_id': source,
               'start': 1, 'end': 5, 'reference_images': image_ids, 'prompt': '使用 <Picture 2> 改变 <Video 1> 中的杯子，保留 <Picture 1> 的颜色。',
               'upscale': False, 'steps': 20, 'resolution': '0.2MP 4:3 - 512x384'}
    try:
        yield manager, request
    finally:
        manager.executor.shutdown(wait=True, cancel_futures=True)


def test_prepared_submission_is_immediate_cancelable_and_failure_isolated(material_case):
    manager, request = material_case
    entered, release = threading.Event(), threading.Event()
    calls = []

    def compile_prompt(_manager, payload):
        calls.append(payload['user_prompt'])
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
            return {'prompt': payload['prompt'], 'optimizer': {'source': 'template'}, 'manifest': []}
        raise ValueError('第二项助手失败')

    with patch('app.clone_materials.compile_material_prompt', side_effect=compile_prompt), \
         patch.object(manager, 'trim_reference_clip') as trim:
        try:
            first = manager.submit('generate-prepared', request)
            assert entered.wait(3)
            assert manager.get(first['id'])['phase'] == 'prompt'
            second = manager.submit('generate-prepared', {**request, 'prompt': '第二项需求'})
            assert manager.get(second['id'])['status'] == 'queued'
            request['prompt'] = '第三项尚未提交的草稿'
            manager.cancel(first['id'])
        finally:
            release.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and manager.get(second['id'])['status'] != 'error':
            time.sleep(.01)
        assert manager.get(first['id'])['status'] == 'canceled'
        assert manager.get(second['id'])['error'] == '第二项助手失败'
        assert calls == [first['request']['user_prompt'], '第二项需求']
        trim.assert_not_called()


def test_prepared_worker_persists_final_prompt_before_generation(material_case):
    manager, request = material_case
    compiled = {"prompt": "Apply <Picture 1> colors and <Picture 2> cup to <Video 1>.",
                "optimizer": {"source": "assistant"}, "manifest": [], "plan": {"test": True}}
    with patch('app.clone_materials.compile_material_prompt', return_value=compiled), \
         patch.object(manager, 'trim_reference_clip', side_effect=RuntimeError('已到达生成准备边界')):
        job = manager.submit('generate-prepared', request)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and manager.get(job['id'])['status'] != 'error':
            time.sleep(.01)
        result = manager.get(job['id'])
    assert result['error'] == '已到达生成准备边界'
    assert result['request']['prompt'] == compiled['prompt']
    assert result['request']['user_prompt'] == request['prompt']
    assert result['request']['prompt_plan'] == compiled['plan']
    assert result['request']['reference_images'] == request['reference_images']
    assert 'prepare_prompt' not in result['request']


@pytest.mark.parametrize('public',[False,True])
def test_only_unconfigured_assistant_uses_neutral_template_without_decoding(material_case,monkeypatch,public):
    monkeypatch.setattr('app.public_release.enabled',lambda:public)
    manager, request = material_case
    request['prompt'] = '  使用 <Picture 2> 修改 <Video 1> 的杯子。\n保留构图。  '
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers', return_value=[]), \
         patch('app.clone_materials._assistant_visuals') as visuals, \
         patch('app.clone_materials.prompt_optimizer.optimize_preferred_prompt') as optimize:
        result = compile_material_prompt(manager, request)
    sections = split_prompt(result['prompt'])
    assert len(sections) == 6
    assert sections['summary'].startswith('[video editing] The target video is an edited version of <Video 1>.')
    assert '4.000-second' in sections['summary']
    assert json.dumps(request['prompt'],ensure_ascii=False) in sections['detailed_description']
    assert 'subtitles' in sections['retention_analysis']
    assert 'stickers' in sections['detailed_description']
    assert 'each picture depicts a different subject' in sections['subject_definitions']
    assert result['optimizer']['source'] == 'template'
    assert 'garment' not in result['prompt']
    assert [item['tag'] for item in result['manifest']] == ['<Video 1>', '<Picture 1>', '<Picture 2>']
    visuals.assert_not_called()
    optimize.assert_not_called()


def test_disabled_assistant_uses_template_without_loading_providers(material_case):
    manager, request = material_case
    with patch('app.clone_materials.prompt_optimizer.load_assistant_settings',return_value={'enabled':False}), \
         patch('app.clone_materials.prompt_optimizer.load_assistant_providers') as providers, \
         patch('app.clone_materials._assistant_visuals') as visuals:
        result=compile_material_prompt(manager,request)
    assert result['optimizer']['source']=='template'
    providers.assert_not_called()
    visuals.assert_not_called()


def test_configured_assistant_receives_real_manifest_and_preserves_original(material_case):
    manager, request = material_case
    original = request['prompt']
    optimized = '<Video 1> uses the colors of <Picture 1> and the cup from <Picture 2>.'
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers', return_value=[{'id': 'test'}]), \
         patch('app.clone_materials._assistant_visuals', side_effect=AssertionError('不应读取视觉素材')) as visuals, \
         patch('app.clone_materials.prompt_optimizer.optimize_preferred_prompt', return_value={
             'prompt': optimized, 'optimizer': {'source': 'assistant', 'name': '测试助手'}}) as optimize:
        result = compile_material_prompt(manager, request)
    assert result['prompt'] == optimized
    assert optimize.call_args.args[0]['prompt'] == original
    assert len(optimize.call_args.args[0]['manifest']) == 3
    assert optimize.call_args.args[0]['text_only'] is True
    assert optimize.call_args.args[0]['images'] == []
    assert optimize.call_args.args[0]['videoFrames'] == []
    visuals.assert_not_called()
    assert request['prompt'] == original


def test_assistant_output_has_no_second_clone_quality_gate(material_case):
    manager, request = material_case
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers', return_value=[{'id': 'test'}]), \
         patch('app.clone_materials._assistant_visuals', return_value={'images': [], 'videoFrames': []}), \
         patch('app.clone_materials.prompt_optimizer.optimize_preferred_prompt', return_value={
             'prompt': 'generic reference generation with invented tracking camera',
             'plan': {}, 'optimizer': {'source': 'assistant'}}):
        result = compile_material_prompt(manager, request)
    assert result['prompt'] == 'generic reference generation with invented tracking camera'


@pytest.mark.parametrize('assisted', [False, True])
def test_normalized_duck_edit_is_used_while_original_aliases_are_preserved(material_case, assisted):
    manager, request = material_case
    original = '将视频1里的两只小鸡换成图片1里的白鸭，保持沙发场景。'
    normalized = '将 <Video 1> 里的两只小鸡换成 <Picture 1> 里的白鸭，保持沙发场景。'
    request.update(user_prompt=original, prompt=normalized)
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers', return_value=[{'id': 'test'}] if assisted else []), \
         patch('app.clone_materials._assistant_visuals', return_value={'images': [], 'videoFrames': []}), \
         patch('app.clone_materials.prompt_optimizer.optimize_preferred_prompt', return_value={
             'prompt': normalized, 'optimizer': {'source': 'assistant'}}) as optimize:
        result = compile_material_prompt(manager, request)
    assert normalized in result['prompt']
    assert request['user_prompt'] == original
    if assisted:
        assert optimize.call_args.args[0]['prompt'] == normalized
    else:
        optimize.assert_not_called()


def test_assistant_failure_stops_without_template_or_overwriting_user_text(material_case):
    manager, request = material_case
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers', return_value=[{'id': 'test'}]), \
         patch('app.clone_materials._assistant_visuals', side_effect=ValueError('视频暂不可解码')), \
         patch('app.clone_materials.prompt_optimizer.optimize_preferred_prompt',side_effect=RuntimeError('接口不可用')), \
         patch('app.clone_materials.compile_material_template') as template:
        with pytest.raises(ValueError,match='接口不可用'):
            compile_material_prompt(manager, request)
        template.assert_not_called()


@pytest.mark.parametrize('failure', ['bad_config', 'provider_failure', 'provider_disappeared'])
def test_configured_provider_failure_cannot_silently_fall_back(material_case, failure):
    manager, request = material_case
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers',
               side_effect=ValueError('配置损坏') if failure=='bad_config' else None, return_value=[{'id':'test'}]), \
         patch('app.clone_materials._assistant_visuals', return_value={'images': [], 'videoFrames': []}), \
         patch('app.clone_materials.prompt_optimizer.optimize_preferred_prompt',return_value={
             'prompt':request['prompt'],'optimizer':{'source':'passthrough',**({'warning':'连接失败'} if failure=='provider_failure' else {})}}), \
         patch('app.clone_materials.compile_material_template') as template:
        with pytest.raises(ValueError,match='未使用默认模板'):
            compile_material_prompt(manager, request)
        template.assert_not_called()


@pytest.mark.parametrize('bad', ['<Picture 3>', '<Video 2>', '<Audio 1>', '[已移除素材：杯子.png]'])
def test_missing_or_removed_references_rejected_before_optimizer(material_case, bad):
    manager, request = material_case
    request['prompt'] = '使用 ' + bad
    with patch('app.clone_materials.prompt_optimizer.optimize_preferred_prompt') as optimize:
        with pytest.raises(ValueError):
            compile_material_prompt(manager, request)
        optimize.assert_not_called()


def test_video_only_request_requires_no_people_or_images(material_case):
    manager, request = material_case
    request.update(reference_images=[], prompt='保持 <Video 1> 镜头与动作，改成水彩风格。')
    manager.validate_generation(request)
    assert request['reference_images'] == []
    assert 'people' not in request
    assert request['user_prompt'] == request['prompt']
    assert request['auto_prompt'] is False


@pytest.mark.parametrize('cloud', [False, True])
def test_template_checks_final_cloud_limit_without_truncating_user_request(material_case, cloud):
    manager, request = material_case
    request['prompt'] = request['user_prompt'] = '保留原片动作。' * 650
    if cloud:
        request['output_duration'] = 4
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers', return_value=[]):
        if cloud:
            with pytest.raises(ValueError, match='未截断'):
                compile_material_prompt(manager,request)
        else:
            result = compile_material_prompt(manager,request)
            assert len(result['prompt']) > 7000
            manager.validate_generation({**request,'prompt':result['prompt']})


def interval_request(request, image_count=2):
    from app.interval_batches import IntervalBatchService,execution_plan
    rows=[]
    for index,(start,end) in enumerate(((1,2),(3,4))):
        rows.append({'id':str(index),'name':str(index),'start':start,'end':end,'target':'前景物体',
                     'instruction':f'物体改为 <Picture {index+1}> 的外观。' if image_count else '物体改成水彩风格。',
                     'refs':[str(index)] if image_count else [],'preserve':['动作','镜头']})
    parent={'settings':request,'image_assets':[{'key':str(index),'asset_id':aid} for index,aid in enumerate(request['reference_images'])]}
    return IntervalBatchService.child_request(parent,rows,execution_plan(rows,6)['jobs'][0],request['source_id'])


def test_window_contract_keeps_timing_and_references_with_assistant_enabled(material_case):
    manager,request=material_case
    child=interval_request(request)
    with patch('app.clone_materials.prompt_optimizer.load_assistant_settings',side_effect=AssertionError('窗口不能进入自由改写')), \
         patch('app.clone_materials._assistant_visuals') as visuals:
        result=compile_material_prompt(manager,child)
    sections=split_prompt(result['prompt'])
    assert len(sections)==6
    assert 'At 00:00.000, through 00:01.000' in sections['detailed_description']
    assert 'At 00:02.000, through 00:03.000' in sections['detailed_description']
    assert '<Picture 1>' in sections['detailed_description'] and '<Picture 2>' in sections['detailed_description']
    assert '物体改为 <Picture 1> 的外观。' in result['prompt']
    assert result['optimizer']['source']=='interval-contract'
    manager.validate_generation({**child,'prompt':result['prompt']})
    visuals.assert_not_called()
    child['interval_edit_plan']['edits'][0]['instruction']='越界使用 <Picture 2>'
    with pytest.raises(ValueError,match='没有对应'):
        compile_material_prompt(manager,child)


def test_window_person_replacement_uses_reference_identity_not_generic_attribute(material_case):
    manager,request=material_case
    child=interval_request(request)
    child['interval_edit_plan']['edits'][0]['instruction']='将 <Video 1> 中的舞者替换为 <Picture 1> 中的男人，保留源服装。'
    result=compile_material_prompt(manager,child);sections=split_prompt(result['prompt'])
    assert '<Subject 1> is the replacement person shown in <Picture 1>' in sections['subject_definitions']
    assert '<Subject 1>: fully_preserved' in sections['retention_analysis']
    assert '<Subject 2>: attribute_transfer' in sections['retention_analysis']
    assert 'not the replacement identity' in sections['retention_analysis']
    assert 'target actor is replaced by <Subject 1>' in sections['detailed_description']
    assert '保留源服装' in sections['detailed_description']
    child['interval_edit_plan']['edits'][0]['instruction']='将舞者改为 <Picture 1> 的人物，保留源服装。'
    result=compile_material_prompt(manager,child)
    assert 'target actor is replaced by <Subject 1>' in result['prompt']


@pytest.mark.parametrize('image_count', [0, 2])
@pytest.mark.parametrize('interval', [False,True])
def test_material_pipeline_submits_exact_prompt_and_order_and_retries_snapshot(material_case, tmp_path, image_count,interval):
    manager, request = material_case
    if not image_count:
        request.update(reference_images=[], prompt='保持 <Video 1> 的动作，改为水彩风格。')
    if interval:
        request=interval_request(request,image_count)
    request['user_prompt'] = request['prompt']
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers',return_value=[]):
        request['prompt'] = compile_material_prompt(manager, request)['prompt']
    original = copy.deepcopy(request)

    def command(_task, args, _env=None):
        assert 'clone_worker.py' not in ' '.join(args)
        assert 'clone_region_worker.py' not in ' '.join(args)
        assert 'clone_preservation_worker.py' not in ' '.join(args)
        target = Path(args[-1])
        if target.suffix == '.mp4':
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'video')
        return {}

    manager.jobs.create.side_effect = RuntimeError('H3 submission boundary')
    with patch.object(manager.executor, 'submit'), patch.object(manager, 'run_command', side_effect=command), \
         patch('app.clone_center.COMFY_INPUT_DIR', tmp_path / 'input'), \
         patch('app.clone_center.prepare_auxiliary') as prepare, patch('app.clone_center.LOGGER.exception'), \
         patch('app.clone_prompt_compiler.compile_lightweight_prompt') as template:
        task = manager.submit('generate', request)
        manager.run(task['id'])
        submitted = manager.jobs.create.call_args.args[0]
        assert submitted['prompt'] == original['prompt']
        assert len(submitted['reference_images']) == image_count
        if image_count:
            assert submitted['reference_images'][0].endswith('-1.png')
            assert submitted['reference_images'][1].endswith('-2.png')
        assert len(submitted['reference_videos']) == 1
        assert submitted['depth_control'] is False
        assert prepare.call_args.kwargs['qwen'] is False
        template.assert_not_called()
        saved = manager.get(task['id'])['request']
        assert saved['user_prompt'] == original['user_prompt']
        assert 'people' not in saved
        retry = manager.submit('generate', {'retry_of': task['id']})
        manager.run(retry['id'])
        assert manager.jobs.create.call_args.args[0]['prompt'] == original['prompt']
        assert manager.get(retry['id'])['request']['reference_images'] == original['reference_images']


def test_compile_endpoint_reuses_shared_optional_assistant(material_case):
    manager, request = material_case
    app = FastAPI()
    with patch('app.clone_center.CloneManager', return_value=manager):
        install_routes(app, Mock(), lambda data: data)
    with patch('app.clone_materials.prompt_optimizer.load_assistant_providers', return_value=[]):
        response = TestClient(app).post('/api/clone/compile-prompt', json=request)
    assert response.status_code == 200
    assert response.json()['optimizer']['source'] == 'template'
    assert len(split_prompt(response.json()['prompt'])) == 6


@pytest.mark.parametrize('duration',[2,14.4166666667,15])
def test_actual_reference_video_stays_within_h3_input_limit(material_case,tmp_path,duration):
    import subprocess
    from app.clone_center import probe
    manager,request=material_case
    folder=manager.folder(request['source_id']);source=folder/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=128x96:rate=24',
                    '-t','16','-c:v','libx264','-preset','ultrafast',str(source)],check=True,capture_output=True)
    metadata=json.loads((folder/'asset.json').read_text());metadata.update(duration=16)
    (folder/'asset.json').write_text(json.dumps(metadata))
    request.update(start=0,end=duration)
    manager.jobs.create.side_effect=RuntimeError('checked real reference at H3 boundary')
    with patch.object(manager.executor,'submit'),patch('app.clone_center.COMFY_INPUT_DIR',tmp_path/'input'), \
         patch('app.clone_center.prepare_auxiliary'),patch('app.clone_center.LOGGER.exception'):
        task=manager.submit('generate',request);manager.run(task['id'])
        assert manager.jobs.create.called,manager.get(task['id']).get('error')
        payload=manager.jobs.create.call_args.args[0]
        path=tmp_path/'input'/payload['reference_videos'][0]
        info=probe(path)
        assert 2<=info['duration']<=15
        assert abs(info['duration']-duration)<=1/24+.001
        data=json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-of','json',str(path)],
                                      capture_output=True,text=True,check=True).stdout)
        assert int(data['streams'][0]['nb_frames'])==round(duration*24)


@pytest.mark.parametrize('field', ['preservation','preservation_settings'])
def test_masked_request_and_retry_are_rejected_but_history_is_kept(material_case, field):
    manager, request = material_case
    request[field] = {'targets':[{'box':[0,0,1,1]}]}
    old = {'id':'d'*32,'kind':'generate','status':'done','request':copy.deepcopy(request),'result':{'video':'/outputs/old.mp4'}}
    manager.tasks[old['id']] = old
    with patch.object(manager.executor,'submit') as submit:
        with pytest.raises(ValueError,match='蒙板'):
            manager.submit('generate',request)
        with pytest.raises(ValueError,match='蒙板'):
            manager.submit('generate',{'retry_of':old['id']})
        with pytest.raises(ValueError,match='已停用'):
            manager.submit('preserve',{'task_id':old['id']})
        assert manager.get(old['id']) == old
        submit.assert_not_called()
    resumed = {**copy.deepcopy(old),'id':'e'*32,'status':'queued'}
    manager.tasks[resumed['id']] = resumed
    manager.folder(resumed['id']).mkdir()
    with patch('app.clone_center.LOGGER.exception'):
        manager.run(resumed['id'])
    assert manager.get(resumed['id'])['status'] == 'error'
    manager.jobs.create.assert_not_called()


def test_assistant_decodes_actual_images_and_only_selected_video_interval(material_case):
    manager, request = material_case
    source = manager.asset(request['source_id'])
    sample = Path(__file__).resolve().parents[1] / 'prototypes/clone-center/assets/sample.mp4'
    shutil.copyfile(sample, manager.folder(source['id']) / source['file'])
    visuals = _assistant_visuals(manager, request, validate_material_request(manager, request))
    assert [image['tag'] for image in visuals['images']] == ['<Picture 1>', '<Picture 2>']
    times = [frame['timeSeconds'] for frame in visuals['videoFrames']]
    assert times[0] == 0 and times[-1] == 3.95
    assert max(b - a for a, b in itertools.pairwise(times)) <= .5
    assert all(frame['dataUrl'].startswith('data:image/jpeg;base64,') for frame in visuals['videoFrames'])


def test_assistant_covers_midclip_action_within_visual_budget(material_case):
    manager, request = material_case
    request.update(start=10, end=40)
    manifest = [{'kind': 'Video'}]
    with patch('app.clone_materials.subprocess.run', return_value=Mock(stdout=b'jpeg')) as decode:
        frames = _assistant_visuals(manager, request, manifest)['videoFrames']
    assert len(frames) == 15
    assert frames[0]['timeSeconds'] == 0
    assert frames[-1]['timeSeconds'] == 29.95
    assert all(10 <= float(call.args[0][4]) < 40 for call in decode.call_args_list)
