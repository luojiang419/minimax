"""蒙版边界、非零入点和多片段图连接必须与原项目一致。"""
import json

import pytest

from app.openjutsu_workflow import build, normalize, title

PAINT = [{'frame': 0, 'width': 16, 'height': 8, 'runs': [0, 3, 16, 4]},
         {'frame': 60, 'width': 16, 'height': 8, 'runs': [1, 2]}]
BOX = [{'frame': 0, 'x': .1, 'y': .2, 'width': .3, 'height': .4}]


def data(**changes):
    return {'mode': 'object', 'pictures': [], 'target': 'jacket', 'change_to': 'red coat',
            'start': 1.25, 'length': 4, 'paint': PAINT, **changes}


def test_painted_mask_tracks_full_section_and_slices_each_clip():
    graph = build(data(keep_outline=True), 'v.mp4', [], 'painted')
    plan = graph[title(graph, 'Object Swap Plan (what to change)')]['inputs']
    assert json.loads(plan['paint']) == PAINT
    assert graph['object_paint']['inputs']['start_frame'] == 0
    sam = graph[title(graph, 'SAM 3.1 track it')]['inputs']
    assert sam['images'] == [title(graph, "SAM video (1008 px, SAM's own size)"), 0]
    assert graph[title(graph, 'Tracked area')]['inputs']['hold_frames'] == 0
    assert graph[title(graph, 'Grow mask')]['inputs']['mask'] == ['object_paint_clip', 0]
    assert graph['object_paint_clip']['inputs']['state'] == [title(graph, 'Current Clip'), 0]
    assert graph[title(graph, 'Turn it grey (shape and movement only)')]['inputs']['size'] == ['object_tight_size', 0]
    assert next(n['inputs']['skip_first_frames'] for n in graph.values() if n['class_type'] == 'VHS_LoadVideo') == 30


@pytest.mark.parametrize('action,moving', [('', False), ('she dances the same routine in sync', True)])
def test_add_placement_replaces_sam_mask_and_keeps_unique_run(action, moving):
    graph = build(data(edit_mode='add', paint=[], placement=BOX, action=action), 'v.mp4', [], 'add')
    plan = graph[title(graph, 'Object Swap Plan (what to change)')]['inputs']
    assert json.loads(plan['placement']) == BOX and plan['keep_outline'] is False
    assert graph[title(graph, 'Grow mask')]['inputs']['mask'] == ['object_placement', 0]
    assert ('object_moving_area' in graph) is moving
    assert any(n['class_type'] == 'SAM3_VideoTrack' for n in graph.values()) is moving
    assert 'ref_videos.ref_video_0' not in graph[title(graph, 'Reference Conditioning')]['inputs']


@pytest.mark.parametrize('paint', [[{**PAINT[0], 'frame': -1}], [PAINT[0], PAINT[0]],
                                  [{**PAINT[0], 'width': 257}], [{**PAINT[0], 'runs': [4, 3, 5, 2]}],
                                  [{**PAINT[0], 'runs': [127, 2]}], [{**PAINT[0], 'frame': 96}],
                                  [{**PAINT[0], 'runs': [True, 2]}], PAINT * 33])
def test_invalid_paint_rejected_before_queue(paint):
    with pytest.raises(ValueError):
        normalize(data(paint=paint))


@pytest.mark.parametrize('changes', [{'edit_mode': 'add', 'paint': [], 'placement': []},
                                    {'edit_mode': 'remove'}, {'edit_mode': 'background'},
                                    {'paint': [], 'placement': BOX},
                                    {'edit_mode': 'add', 'paint': [], 'placement': [{**BOX[0], 'x': .9}]}])
def test_region_mode_mismatch_and_out_of_bounds_rejected(changes):
    with pytest.raises(ValueError):
        normalize(data(**changes))
