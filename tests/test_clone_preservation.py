import copy
import json
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pytest

from app.clone_center import CloneManager
from app.clone_preservation import (
    composite_subject_frame,
    protection_mask,
    validate_preservation,
)


def test_source_subtitle_overlapping_target_and_unselected_object_are_preserved():
    source = np.full((96, 128, 3), 90, np.uint8)
    source[25:70, 15:55] = (220, 190, 170)
    source[35:65, 90:110] = (15, 100, 200)  # 未选对象
    source[56:62, 10:90] = (255, 250, 220)  # 原字幕横跨替换对象
    generated = np.full_like(source, 30)
    generated[35:70, 20:55] = (150, 210, 255)
    source_mask = np.zeros(source.shape[:2], np.uint8)
    source_mask[25:70, 15:55] = 255
    generated_mask = np.zeros_like(source_mask)
    generated_mask[35:70, 20:55] = 255
    settings = validate_preservation({'targets':[{'box':[.1,.2,.5,.8]}],
        'protected':[{'box':[0,56/96,1,62/96]}]}, 4)
    protected = protection_mask(source.shape[:2], settings['protected'], 1)
    output, effective = composite_subject_frame(source, generated, source_mask, generated_mask, protected)
    assert np.array_equal(output[~effective], source[~effective])
    assert np.array_equal(output[protected], source[protected])
    assert np.array_equal(output[35:65,90:110], source[35:65,90:110])
    assert not np.any(effective & protected)
    assert np.any(output[40:50,30:45] != source[40:50,30:45])
    assert np.array_equal(source[56:62,10:90], np.full((6,80,3),(255,250,220),np.uint8))


def test_protection_is_timed_and_other_frames_are_not_silently_protected():
    regions = [{'box':[.2,.2,.6,.6], 'start':0, 'end':2/30}]
    assert np.any(protection_mask((100,100),regions,1/30))
    assert not np.any(protection_mask((100,100),regions,2/30))


@pytest.mark.parametrize('settings', [
    {'targets':[]}, {'targets':[{'box':[0,0,1,1], 'end':5}]},
    {'targets':[{'box':[0,0,True,1]}]}, {'targets':[{'box':[0,0,float('nan'),1]}]},
    {'targets':[{'box':[.5,.5,.1,.9]}]}, {'targets':[{'box':[0,0,1,1], 'start':True}]},
])
def test_invalid_scope_is_rejected(settings):
    with pytest.raises((TypeError, ValueError)):
        validate_preservation(settings,4)


@pytest.fixture
def preservation_case(tmp_path):
    manager = CloneManager(Mock(),lambda data:data,root=tmp_path/'clone')
    source, task_id = 'a'*32, 'b'*32
    folder = manager.folder(source)
    folder.mkdir()
    (folder/'source.mp4').write_bytes(b'source')
    (folder/'asset.json').write_text(json.dumps({'id':source,'kind':'video','file':'source.mp4','duration':6,'width':128,'height':96}),encoding='utf-8')
    output = tmp_path/'web'
    output.mkdir()
    (output/'candidate.mp4').write_bytes(b'candidate')
    request = {'input_mode':'materials','reference_mode':'prompt_video','source_id':source,'start':1,'end':5,
        'reference_images':[],'prompt':'仅替换鸭子，保留原字幕。','upscale':True,'steps':20,'resolution':'0.2MP 4:3 - 512x384'}
    manager.tasks[task_id] = {'id':task_id,'kind':'generate','status':'done','request':request,
        'result':{'original_video':'/outputs/candidate.mp4','video':'/outputs/candidate.mp4'}}
    settings = {'task_id':task_id,'targets':[{'box':[.1,.2,.6,.8]}], 'protected':[{'box':[0,.8,1,1]}]}
    try:
        with patch('app.clone_center.WEB_OUTPUT_DIR',output):
            yield manager, settings, output
    finally:
        manager.executor.shutdown(wait=True,cancel_futures=True)


def test_preservation_uses_server_snapshot_and_never_submits_h3(preservation_case):
    manager, settings, output = preservation_case
    original = copy.deepcopy(manager.get(settings['task_id']))

    def command(_id, args, _env):
        config = json.loads(Path(args[-1]).read_text(encoding='utf-8'))
        assert config['generated'] == str((output/'candidate.mp4').resolve())
        assert config['start'] == 1 and config['end'] == 5
        assert config['settings']['protected'][0]['box'] == [0,.8,1,1]
        Path(config['output']).write_bytes(b'composited')
        Path(config['output']).with_suffix('.mkv').write_bytes(b'lossless')
        return {'outside_edit_max_error':0,'protected_max_error':0,'fps':30}

    with patch.object(manager.executor,'submit'), patch('app.clone_center.prepare_auxiliary',return_value={'tracking_python':'deps'}), \
         patch.object(manager,'run_command',side_effect=command), patch.object(manager,'gpu_work',side_effect=lambda _,fn:fn()), \
         patch.object(manager,'trim_reference_clip'):
        task = manager.submit('preserve',{**settings,'generated':'C:/untrusted.mp4'})
        settings['targets'][0]['box'][0] = .3
        manager.run(task['id'])
    done = manager.get(task['id'])
    assert done['status'] == 'done'
    assert done['request']['preservation']['targets'][0]['box'][0] == .1
    assert done['request']['upscale'] is False
    assert done['result']['preservation']['protected_max_error'] == 0
    manager.jobs.create.assert_not_called()
    assert manager.get(original['id']) == original


def test_new_material_generation_validates_scope_and_disables_whole_frame_upscale(preservation_case):
    manager, settings, _ = preservation_case
    request = copy.deepcopy(manager.get(settings['task_id'])['request'])
    request['preservation_settings'] = settings
    manager.validate_generation(request)
    assert request['upscale'] is False
    assert request['input_contract']['fidelity'] == 'masked_composite'
    request['preservation_settings']['targets'][0]['end'] = 10
    with pytest.raises(ValueError):
        manager.validate_generation(request)


def test_history_preservation_cancellation_is_not_overwritten_by_done(preservation_case):
    manager, settings, _ = preservation_case

    def preserve(id, *_args):
        manager.cancel(id)
        return {}

    with patch.object(manager.executor,'submit'), patch.object(manager,'preserve_media',side_effect=preserve):
        task = manager.submit('preserve',settings)
        manager.run(task['id'])
        assert manager.get(task['id'])['status'] == 'canceled'
        retry = manager.submit('generate',{'retry_of':task['id'],'upscale':True})
        assert retry['request']['upscale'] is False


def test_api_cannot_forge_internal_preservation_files_or_use_remote_output(preservation_case):
    manager, settings, _ = preservation_case
    original = copy.deepcopy(manager.get(settings['task_id'])['request'])
    with patch.object(manager.executor,'submit'):
        with pytest.raises(ValueError,match='不能指定文件路径'):
            manager.submit('generate',{**original,'preservation':{'source':'C:/private.mp4'}})
        manager.tasks[settings['task_id']]['result']['original_video'] = '/outputs/%2e%2e%2fprivate.mp4'
        with pytest.raises(ValueError):
            manager.submit('preserve',settings)


@pytest.mark.parametrize('cancel_during_composite', [False, True])
def test_normal_generation_composites_after_h3_and_keeps_cancellation(preservation_case, cancel_during_composite):
    manager, settings, output = preservation_case
    request = copy.deepcopy(manager.get(settings['task_id'])['request'])
    request['preservation_settings'] = settings
    manager.jobs.create.return_value = Mock(id='h3-completed')
    manager.jobs.get.return_value = Mock(status='done', message='done', progress=100,
                                         output='/outputs/raw.mp4', sampling_timing=None)

    def command(_id, args, _env=None):
        target = Path(args[-1])
        if target.suffix == '.mp4':
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'generated')
        return {}

    def preserve(id, payload, directory, env, generated, scope):
        manager.jobs.get.assert_called_with('h3-completed')
        assert generated.is_file()
        assert payload['upscale'] is False
        assert scope['protected'][0]['box'] == [0,.8,1,1]
        if cancel_during_composite:
            manager.cancel(id)
            return {}
        return {'video':'/outputs/preserved.mp4', 'original_video':'/outputs/preserved.mp4',
                'generated_video':f'/outputs/{generated.name}', 'preservation':{'protected_max_error':0}}

    with patch.object(manager.executor,'submit'), patch.object(manager,'run_command',side_effect=command), \
         patch('app.clone_center.COMFY_INPUT_DIR',output/'input'), patch('app.clone_center.prepare_auxiliary'), \
         patch.object(manager,'preserve_media',side_effect=preserve) as composite:
        task = manager.submit('generate', request)
        manager.run(task['id'])
    done = manager.get(task['id'])
    composite.assert_called_once()
    if cancel_during_composite:
        assert done['status'] == 'canceled'
        assert not done.get('result')
    else:
        assert done['status'] == 'done', done.get('message')
        assert done['result']['video'] == '/outputs/preserved.mp4'
        assert done['result']['original_video'] == '/outputs/preserved.mp4'
        assert 'upscaled_video' not in done['result']
