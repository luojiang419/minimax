"""视频创作与克隆共用的正式提交入口，参考视频必须经过分块显存保护。"""
from unittest.mock import Mock

import pytest

from app.acceleration import validate_acceleration_prompt
from app.job_store import JobStore
from tests.test_h3_auto_acceleration import make_center


@pytest.mark.parametrize('capacity', [8, 12, 15.5, 16, 16.5, None, 24, 48])
@pytest.mark.parametrize('workflow_id', [None, '__legacy__', 'h3-default'])
def test_video_reference_submission_preserves_specs_and_bounds_memory(tmp_path, monkeypatch, capacity, workflow_id):
    jobs = make_center(tmp_path, monkeypatch)
    monkeypatch.setattr(jobs, 'gpu_memory_total_gb', lambda: capacity)
    # 覆盖默认兼容入口和显式标准工作流；模型下载本身由已有专项测试覆盖。
    workflow = None if workflow_id != 'h3-default' else {
        'id': workflow_id, 'name': '标准视频生成', 'family': 'h3', 'steps': 12, 'cfg': 1,
        'settings': {'components': {}, 'loras': [], 'workflow_route': 'REF2VA'},
    }
    monkeypatch.setattr('app.workflow_center.Center.resolve', lambda *_a, **_kw: workflow)
    manager = jobs.JobManager(store=JobStore(tmp_path/'jobs.sqlite3'), library=Mock(), migrate_legacy=False)
    manager._executor.shutdown()
    manager._executor = Mock()
    manager._comfy = Mock()
    manager._comfy.startup_status.return_value = {}
    data = {'workflow_id': workflow_id, 'mode': 'references', 'prompt': 'Keep the source action and replace the lead.',
            'resolution': '0.4MP 9:16 - 480x864', 'duration': 13, 'steps': 20, 'seed': 42,
            'reference_images': ['person.png'], 'reference_videos': ['source.mp4'], 'reference_audios': ['voice.wav']}
    job = manager.create(data)
    _, _, graph, request = manager._executor.submit.call_args.args
    assert (job.resolution, job.duration, job.steps, job.seed) == (data['resolution'], 13, 20, 42)
    assert job.resolution_adjustment == ''
    assert request.reference_videos == ('source.mp4',) and request.reference_audios == ('voice.wav',)
    assert (graph['104']['inputs']['width'], graph['104']['inputs']['height']) == (480, 864)
    assert graph['104']['inputs']['length'] == 328 and graph['9']['inputs']['steps'] == 20
    assert graph['301']['inputs']['file'] == 'source.mp4'
    assert graph['104']['inputs']['ref_video_audios.ref_video_audio_0'] == ['311', 1]
    bounded = capacity is None or capacity <= 16.5
    assert job.acceleration_mode == ('standard' if bounded else 'sage_attention')
    validate_acceleration_prompt(graph, job.acceleration_mode, nsfw_enabled=False)
    if bounded:
        assert request.memory_chunk_rows == 2048
        assert graph['16']['inputs']['model'] == ['504', 0]
        assert graph['504']['inputs'] == {'model': ['503', 0], 'residency': '0 blocks'}
        assert graph['503']['inputs']['qkv_streaming_mode'] == 'Forced'
        assert graph['503']['inputs']['precision_mode'] == 'Preserve native'
        assert graph['503']['inputs']['kitchen_v_memory_mode'] == 'Lower VRAM (slower)'
        assert not any(n['class_type'] == 'PathchSageAttentionKJ' for n in graph.values())
    else:
        assert request.memory_chunk_rows is None and '503' not in graph and '504' not in graph
