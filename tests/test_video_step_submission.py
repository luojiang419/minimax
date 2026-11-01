"""显式视频步数贯通请求、执行器与持久化任务，不覆盖工作流默认值。"""
from copy import deepcopy
from unittest.mock import Mock

import pytest

import app.config as config
import app.jobs as jobs
from app.job_store import JobStore


@pytest.mark.parametrize('requested', [None, 4, 28])
def test_video_workflow_uses_requested_steps_and_snapshots_actual_value(tmp_path, monkeypatch, requested):
    workflow = {'id': 'custom-video', 'name': '测试视频', 'family': 'H3', 'steps': 20, 'cfg': 1,
                'settings': {'components': {}, 'loras': [], 'workflow_steps': 20}}
    monkeypatch.setattr('app.workflow_center.Center.resolve', lambda *_a, **_kw: deepcopy(workflow))
    monkeypatch.setattr(jobs, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(config, 'OUTPUT_DIR', tmp_path/'outputs')
    monkeypatch.setattr(jobs, 'gpu_memory_total_gb', lambda: 32)
    monkeypatch.setattr(jobs, 'acceleration_mode', lambda: 'turbo_8step')
    monkeypatch.setattr(jobs, 'nsfw_enabled', lambda: False)
    manager = jobs.JobManager(store=JobStore(tmp_path/'jobs.sqlite3'), library=Mock(), migrate_legacy=False)
    manager._comfy = Mock()
    manager._comfy.startup_status.return_value = {}
    manager._executor.shutdown()
    manager._executor = Mock()
    payload = {'prompt': '小猫沿海边散步', 'duration': 2, 'workflow_id': workflow['id']}
    if requested is not None:
        payload['steps'] = requested
    job = manager.create(payload)
    expected = requested if requested is not None else 20
    assert job.steps == job.workflow['steps'] == job.external_models['workflow_steps'] == expected
    assert job.acceleration_mode == 'standard'
    actual_request = manager._executor.submit.call_args.args[3]
    assert actual_request.steps == expected
    graph = manager._executor.submit.call_args.args[2]
    assert any(node.get('inputs', {}).get('steps') == expected for node in graph.values())
    saved = JobStore(tmp_path/'jobs.sqlite3').get(job.id)
    assert saved['steps'] == saved['external_models']['workflow_steps'] == expected
    assert workflow['steps'] == workflow['settings']['workflow_steps'] == 20
