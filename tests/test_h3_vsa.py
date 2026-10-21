"""VSA 权重/采样契约和切换重启的安全边界。"""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from app.comfy_client import ComfyClient, ComfyError
from app.h3_workflow import build_prompt, sanitize_request
from app.h3_vsa import VSA_MODEL, validate_prompt


class VSAContractTests(unittest.TestCase):
    def prompt(self, **overrides):
        request = sanitize_request({'prompt':'A sailboat on the ocean.', 'resolution':'0.2MP 16:9 - 608x352',
                                    'duration':1, 'seed':42, **overrides})
        return build_prompt(request, acceleration_mode='vsa_4step', nsfw_enabled=False)

    def test_strict_vsa_is_in_sampler_model_chain(self):
        graph = self.prompt()
        validate_prompt(graph)
        self.assertEqual(graph['6']['inputs']['unet_name'], VSA_MODEL)
        self.assertEqual(graph['9']['inputs']['steps'], 4)
        graph['16']['inputs']['model'] = ['6', 0]
        with self.assertRaisesRegex(ValueError, '未连接'):
            validate_prompt(graph)

    def test_incompatible_reference_and_lora_fail_before_execution(self):
        with self.assertRaisesRegex(ValueError, '仅支持'):
            self.prompt(first_frame='test.png')
        request = sanitize_request({'prompt':'ocean', 'duration':1})
        with self.assertRaisesRegex(ValueError, '关闭额外 LoRA'):
            build_prompt(request, acceleration_mode='vsa_4step', nsfw_enabled=True)

    def test_wrong_weights_and_dense_fallback_are_rejected(self):
        graph = self.prompt()
        graph['507']['inputs']['failure_mode'] = 'fallback'
        with self.assertRaisesRegex(ValueError, '严格'):
            validate_prompt(graph)
        graph = self.prompt()
        graph['6']['inputs']['unet_name'] = 'ordinary.safetensors'
        with self.assertRaisesRegex(ValueError, '匹配'):
            validate_prompt(graph)


class AccelerationRestartTests(unittest.TestCase):
    def test_new_video_waits_until_mode_restart_finishes(self):
        from app.jobs import JobManager
        manager = JobManager.__new__(JobManager)
        manager._comfy = Mock()
        manager._comfy.startup_status.return_value = {'restarting':True}
        with self.assertRaisesRegex(ValueError, '首页显示就绪'):
            manager.create({'prompt':'ocean'})

    def test_busy_queue_is_preserved_and_duplicate_request_is_coalesced(self):
        client = ComfyClient()
        waiting = threading.Event()
        release = threading.Event()

        def pending(_):
            waiting.set()
            release.wait(2)
            return False

        with tempfile.TemporaryDirectory() as directory, \
             patch('app.comfy_client.RUNTIME_DIR', Path(directory)), \
             patch('app.gpu_scheduler.videos_pending', side_effect=pending), \
             patch('app.comfy_client._is_tcp_port_in_use', return_value=True), \
             patch.object(client, '_get_json', return_value={'queue_running':[], 'queue_pending':[]}), \
             patch.object(client, '_stop_exclusive_local_backend') as stop, \
             patch.object(client, '_start_in_background') as start:
            first = client.request_restart()
            self.assertTrue(waiting.wait(1))
            self.assertFalse(stop.called)
            second = client.request_restart()
            self.assertEqual(first['attempt'], second['attempt'])
            self.assertEqual(second['state'], 'waiting_restart')
            release.set()
            client._restart_future.result(3)
            stop.assert_called_once_with(source='acceleration_mode_changed')
            start.assert_called_once()
            self.assertFalse(client.startup_status()['restarting'])
        client._startup_executor.shutdown()

    def test_restart_failure_stays_visible(self):
        client = ComfyClient()
        with tempfile.TemporaryDirectory() as directory, \
             patch('app.comfy_client.RUNTIME_DIR', Path(directory)), \
             patch('app.gpu_scheduler.videos_pending', return_value=False), \
             patch('app.comfy_client._is_tcp_port_in_use', return_value=True), \
             patch.object(client, '_get_json', side_effect=ComfyError('无法确认队列')):
            client.request_restart()
            client._restart_future.result(3)
        state = client.startup_status()
        self.assertEqual(state['state'], 'failed')
        self.assertIn('无法确认队列', state['error'])
        self.assertFalse(state['restarting'])
        client._startup_executor.shutdown()
