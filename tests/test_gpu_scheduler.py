"""跨进程视频优先级、故障恢复及图片 CPU/GPU 清理屏障。"""
import json
import os
import subprocess
import sys
from unittest.mock import Mock

import pytest

from app.comfy_client import ComfyClient
from app.gpu_scheduler import (
    image_gpu_slot,
    mark_image_models,
    mark_video_models,
    release_image_models,
    video_gpu_slot,
    videos_pending,
)


def test_dead_process_and_reused_pid_tickets_are_removed(tmp_path):
    import psutil
    directory = tmp_path / 'runtime/video-priority'
    directory.mkdir(parents=True)
    (directory / 'dead.json').write_text(json.dumps({'pid': -1, 'created': 0}))
    (directory / 'reused.json').write_text(json.dumps({
        'pid': os.getpid(), 'created': psutil.Process().create_time() - 1,
    }))
    assert not videos_pending(tmp_path)
    assert not list(directory.iterdir())


def test_video_tickets_are_visible_across_processes_and_recover_after_exit(tmp_path):
    script = '''
import sys
from pathlib import Path
from app.gpu_scheduler import reserve_video
reserve_video(Path(sys.argv[1]), 'remote-api-video')
print('ready', flush=True)
input()
'''
    process = subprocess.Popen([sys.executable, '-c', script, str(tmp_path)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    try:
        assert process.stdout.readline().strip() == 'ready'
        assert videos_pending(tmp_path)
    finally:
        process.communicate('\n', timeout=10)
    assert process.returncode == 0
    assert not videos_pending(tmp_path)


def test_image_residency_survives_failed_cleanup_and_is_cleared_only_on_success(tmp_path):
    comfy = Mock()
    assert not release_image_models(tmp_path, comfy)
    comfy.ensure_running.assert_not_called()
    mark_image_models(tmp_path)
    comfy.release_models_for_switch.side_effect = RuntimeError('cleanup failed')
    with pytest.raises(RuntimeError, match='cleanup failed'):
        release_image_models(tmp_path, comfy)
    assert (tmp_path / 'runtime/image-model-resident.json').exists()
    comfy.release_models_for_switch.side_effect = None
    assert release_image_models(tmp_path, comfy)
    assert not release_image_models(tmp_path, comfy)


def test_video_cleanup_resets_executor_then_crosses_two_confirmed_loop_boundaries():
    client = ComfyClient()
    calls = Mock()
    client._get_json = Mock(return_value={})
    client.free_memory = calls.free
    client.release_cache_between_jobs = calls.barrier
    try:
        client.release_models_for_switch()
        assert [call[0] for call in calls.mock_calls] == ['free', 'barrier', 'barrier']
    finally:
        client._startup_executor.shutdown()


def test_video_cleanup_rejects_running_backend_before_requesting_unload():
    client = ComfyClient()
    client._get_json = Mock(return_value={'queue_running': [[0, 'other-task']]})
    client.free_memory = Mock()
    try:
        with pytest.raises(RuntimeError, match='尚有任务'):
            client.release_models_for_switch()
        client.free_memory.assert_not_called()
    finally:
        client._startup_executor.shutdown()


def test_image_timeout_does_not_leave_a_ticket_blocking_video(tmp_path):
    mark_video_models(tmp_path)
    with pytest.raises(TimeoutError), image_gpu_slot(tmp_path, timeout=0):
        pytest.fail('超时图片不应取得 GPU')
    assert not list((tmp_path / 'runtime/image-priority').glob('*.json'))
    with video_gpu_slot(tmp_path, timeout=1):
        pass
