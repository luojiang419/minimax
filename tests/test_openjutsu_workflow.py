"""验证上游图适配后的连接、模式语义及防串片边界。"""
import json
from pathlib import Path

import pytest

from app.openjutsu_workflow import build, inspect, normalize, title


def settings(mode='simple', count=1, **changes):
    return {'mode': mode, 'pictures': [{'id': str(i), 'role': 'the dancer' if i == 0 else ''} for i in range(count)], **changes}


@pytest.mark.parametrize('mode,count', [('simple', 1), ('advanced', 1), ('advanced', 4), ('advanced_maxq', 2),
                                        ('object', 0), ('object', 1), ('mask', 0), ('face', 1), ('color', 0)])
@pytest.mark.parametrize('hat,lip', [(True, True), (False, False)])
def test_all_modes_keep_soundtrack_and_valid_links(mode, count, hat, lip):
    graph = build(settings(mode, count, hat_fix=hat, no_lip_sync=lip, change_to='red coat'), 'video.mp4', ['ref.png'] * count, 'job')
    videos = [key for key, n in graph.items() if n['class_type'] == 'VHS_LoadVideo']
    for key in videos:
        if mode != 'mask':
            assert graph[key + '_soundtrack']['class_type'] == 'H3SoundtrackOrSilence'
        readers = [n for node_id, n in graph.items() if node_id != key + '_soundtrack' and [key, 2] in n['inputs'].values()]
        assert not readers, '所有音轨读者都须走有声/无声兼容入口'
    assert len([n for n in graph.values() if n['class_type'] == 'LoadImage']) == count


def test_custom_canvas_crops_before_sam_and_motion_without_rewiring_audio():
    graph = build(settings(resolution='custom', width=384, height=256, start=1.5, length=3.5), 'video.mp4', ['p.png'], 'job')
    video = title(graph, 'Source video (people get replaced)')
    assert graph[video]['inputs']['skip_first_frames'] == 36
    assert graph[video]['inputs']['frame_load_cap'] == 84
    assert graph['custom_size']['inputs']['image'] == [video, 0]
    assert not any([video, 0] in n['inputs'].values() for key, n in graph.items() if key != 'custom_size')
    assert graph[video + '_soundtrack']['inputs']['audio'] == [video, 2]


def test_roles_pruned_and_independent_runs_never_resume_other_jobs():
    data = settings('advanced', 2)
    first = build(data, 'v.mp4', ['a.png', 'b.png'], 'first')
    second = build(data, 'v.mp4', ['a.png', 'b.png'], 'second')
    plan = first[title(first, 'Swap Plan (roles, seed, size)')]['inputs']
    assert plan['roles'].startswith('the dancer')
    run = lambda graph: next(n['inputs']['run_name'] for n in graph.values() if n['class_type'] == 'MiniMaxH3ChainPlanModern')
    assert run(first) != run(second)
    assert not any(n.get('_meta', {}).get('title') in ('Picture 3', 'Picture 4', 'Describe picture 3') for n in first.values())


@pytest.mark.parametrize('mode', ['remove', 'change', 'background'])
def test_object_modes_keep_correct_edit_and_reference_semantics(mode):
    graph = build(settings('object', 0, edit_mode=mode, target='jacket', change_to='red jacket'), 'v.mp4', [], 'j')
    plan = graph[title(graph, 'Object Swap Plan (what to change)')]['inputs']
    assert plan['mode'] == mode
    assert plan['target'] == 'jacket'
    ref = graph[title(graph, 'Reference Conditioning')]['inputs']
    assert 'ref_images.ref_image_0' not in ref
    assert ('ref_videos.ref_video_0' in ref) == (mode == 'background')
    assert graph[title(graph, 'Grow mask')]['inputs'].get('flip_input', False) == (mode == 'background')


@pytest.mark.parametrize('change', [{'seed': True}, {'steps': 0}, {'steps': 1.5}, {'length': float('nan')},
                                    {'motion': 700}, {'hat_fix': 'true'}, {'mode': '../simple'},
                                    {'resolution': 'custom', 'width': 385}, {'pictures': []}])
def test_invalid_settings_fail_before_any_backend_work(change):
    with pytest.raises(ValueError):
        normalize(settings(**change))


def test_inspection_rejects_unknown_nodes_and_unavailable_model_names():
    report = inspect({'1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': '../../secret'}},
                      '2': {'class_type': 'MissingNode', 'inputs': {}}},
                     {'UNETLoader': {'input': {'required': {'unet_name': [['available.safetensors']]}}}})
    assert not report['ok']
    assert report['missing_nodes'] == ['MissingNode']
    assert report['missing_models'] == [{'name': '../../secret', 'folder': 'diffusion_models'}]


def test_face_selector_uses_pinned_runtime_enum():
    graph = build(settings('face', 1), 'video.mp4', ['ref.png'], 'job')
    assert {n['inputs']['select'] for n in graph.values() if n['class_type'] == 'H3FaceTrackCrop'} == {'largest_face'}


def test_linux_face_detectors_use_native_registry_separators(monkeypatch):
    from types import SimpleNamespace
    from app import openjutsu_workflow
    monkeypatch.setattr(openjutsu_workflow,'os',SimpleNamespace(name='posix'))
    graph=build(settings('face',1),'video.mp4',['ref.png'],'job')
    for node in graph.values():
        if node['class_type']=='H3FaceTrackCrop':
            assert node['inputs']['detector']=='bbox/face_yolov8m.pt'
            assert node['inputs']['fallback_detector'] in {'none','segm/person_yolov8m-seg.pt'}


def test_new_runtime_manifest_is_cumulative_and_same_for_images_and_video():
    root = Path(__file__).resolve().parents[1]
    h3 = json.loads((root / 'scripts/h3-dependencies.json').read_text())
    assert h3 == json.loads((root / 'scripts/qwen21-dependencies.json').read_text())
    assert h3['comfy_version'] == '0.43.0'
    assert {'h3', 'qwen-image-2.1', 'fasth3-vsa', 'h3-turing-fp32-fallback', 'openjutsu'} <= set(h3['features'])
    assert h3['packages']['torch'] == '2.11.0+cu130'
    assert 'comfy/comfy/ldm/qwen_image21/cache.py' in h3['backend']['files']
    assert 'custom_nodes/comfyui-h3-oneclick-swap/__init__.py' in h3['nodes']['files']
