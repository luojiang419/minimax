"""VSA 权重/采样契约和切换重启的安全边界。"""
import tempfile
import threading
import unittest
import hashlib
import json
from pathlib import Path
from unittest.mock import patch, Mock
from zipfile import ZipFile

from app.comfy_client import ComfyClient, ComfyError
from app.h3_workflow import build_prompt, sanitize_request
from app.h3_vsa import VSA_MODEL, prepare_dependencies, validate_prompt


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


class VSAOnDemandTests(unittest.TestCase):
    def setUp(self):
        self.client = ComfyClient()
        self.addCleanup(self.client._startup_executor.shutdown)
        self.model = patch('app.h3_vsa.prepare_model').start()
        self.addCleanup(patch.stopall)

    def test_model_then_optional_nodes_are_prepared_without_starting_backend(self):
        calls = []
        self.model.side_effect = lambda *args: calls.append('model')
        with patch('app.h3_vsa.prepare_dependencies',
                   side_effect=lambda *args: calls.append('nodes')), \
             patch.object(self.client, 'ensure_running') as start:
            self.client.prepare_vsa_model()
        self.assertEqual(calls, ['model', 'nodes'])
        start.assert_not_called()

    def test_optional_node_install_checks_queue_before_stopping_backend(self):
        def install(root, comfy, emit, before_install, canceled):
            before_install()
        with patch('app.h3_vsa.prepare_dependencies', side_effect=install), \
             patch('app.comfy_client._is_tcp_port_in_use', return_value=True), \
             patch.object(self.client, '_stop_exclusive_local_backend') as stop, \
             patch.object(self.client, '_get_json', return_value={'queue_running': [[0, 'busy']]}):
            with self.assertRaisesRegex(ComfyError, '仍有任务'):
                self.client.prepare_vsa_model()
            stop.assert_not_called()
        with patch('app.h3_vsa.prepare_dependencies', side_effect=install), \
             patch('app.comfy_client._is_tcp_port_in_use', return_value=True), \
             patch.object(self.client, '_stop_exclusive_local_backend') as stop, \
             patch.object(self.client, '_get_json', return_value={'queue_running': [], 'queue_pending': []}):
            self.client.prepare_vsa_model()
            stop.assert_called_once_with(source='vsa_dependency_install')

    def test_canceled_download_does_not_install_nodes(self):
        with patch('app.h3_vsa.prepare_dependencies') as prepare:
            with self.assertRaisesRegex(InterruptedError, '取消'):
                self.client.prepare_vsa_model(canceled=lambda: True)
            prepare.assert_not_called()

    def test_remote_backend_is_untouched(self):
        with patch('app.comfy_client.COMFY_HOST', '192.0.2.1'), \
             patch('app.h3_vsa.prepare_dependencies') as prepare:
            self.client.prepare_vsa_model()
            self.model.assert_not_called()
            prepare.assert_not_called()


class VSANodeRecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.comfy = self.root / 'vendor/ComfyUI'
        self.comfy.mkdir(parents=True)
        (self.comfy / 'main.py').write_bytes(b'original core')
        self.files = {'custom_nodes/minimax_fasth3_vsa/' + name: name.encode()
                      for name in ('__init__.py', 'nodes.py', 'vsa.py', 'LICENSE')}
        self.archive = self.root / 'nodes.zip'
        with ZipFile(self.archive, 'w') as bundle:
            for name, data in self.files.items():
                bundle.writestr(name, data)
            bundle.writestr('custom_nodes/shared/__init__.py', b'do not install')
        self.spec = {'version': 'test', 'urls': ['https://modelscope.cn/models/test/nodes.zip'],
                     'size': self.archive.stat().st_size,
                     'sha256': hashlib.sha256(self.archive.read_bytes()).hexdigest(),
                     'files': {name: hashlib.sha256(data).hexdigest() for name, data in self.files.items()}}
        (self.root / 'scripts').mkdir()
        (self.root / 'scripts/h3-vsa-models.json').write_text(json.dumps({'nodes': self.spec}))
        self.download = patch('app.h3_vsa.download_verified', return_value=self.archive).start()
        self.addCleanup(patch.stopall)

    def test_only_vsa_source_is_installed_then_reused_without_download_or_restart(self):
        stop = Mock()
        self.assertTrue(prepare_dependencies(self.root, self.comfy, before_install=stop))
        stop.assert_called_once()
        self.assertEqual((self.comfy / 'main.py').read_bytes(), b'original core')
        self.assertFalse((self.comfy / 'custom_nodes/shared').exists())
        for name, data in self.files.items():
            self.assertEqual((self.comfy / name).read_bytes(), data)
        self.download.reset_mock()
        stop.reset_mock()
        self.assertFalse(prepare_dependencies(self.root, self.comfy, before_install=stop))
        self.download.assert_not_called()
        stop.assert_not_called()

    def test_busy_or_corrupt_restore_does_not_modify_installed_runtime(self):
        with self.assertRaisesRegex(RuntimeError, 'busy'):
            prepare_dependencies(self.root, self.comfy, before_install=Mock(side_effect=RuntimeError('busy')))
        self.assertFalse((self.comfy / 'custom_nodes').exists())
        with ZipFile(self.archive, 'w') as bundle:
            for name in self.files:
                bundle.writestr(name, b'corrupt')
        stop = Mock()
        with self.assertRaisesRegex(ValueError, '解压校验失败'):
            prepare_dependencies(self.root, self.comfy, before_install=stop)
        stop.assert_not_called()
        self.assertFalse((self.comfy / 'custom_nodes').exists())

    def test_published_vsa_files_match_current_complete_manifests(self):
        root = Path(__file__).resolve().parents[1]
        optional = json.loads((root / 'scripts/h3-vsa-models.json').read_text())['nodes']
        for name in ('h3-dependencies', 'qwen21-dependencies'):
            full = json.loads((root / f'scripts/{name}.json').read_text())['nodes']['files']
            self.assertTrue(optional['files'])
            self.assertTrue(all(full.get(path) == digest for path, digest in optional['files'].items()))
