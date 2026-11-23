import threading
import unittest
import importlib.util
import sys
import tempfile
from dataclasses import replace
from types import ModuleType, SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

from app.comfy_client import ComfyClient, ComfyError, _clean_network_env
from app.comfy_progress import ProgressObserver
from app.h3_workflow import sanitize_request, build_prompt
from app.jobs import Job, JobManager


class H3StallRecoveryTests(unittest.TestCase):
    def setUp(self):
        settings = patch('app.external_models.load_settings', return_value={'h3': {}})
        settings.start()
        self.addCleanup(settings.stop)

    def test_backend_logs_use_utf8_and_do_not_inherit_http_proxy(self):
        with patch.dict("os.environ", {"HTTP_PROXY": "http://proxy.invalid"}):
            env = _clean_network_env()
        self.assertNotIn("HTTP_PROXY", env)
        self.assertEqual(env["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(env["PYTHONUTF8"], "1")

    def test_diagnostics_wraps_registered_node_and_emits_real_stage_events(self):
        class RegisteredNode:
            @classmethod
            def execute(cls, clip, vae):
                return (vae.encode("image"), clip.tokenize("text"),
                        clip.encode_from_tokens_scheduled("tokens"))
        memory = ModuleType("comfy.model_management")
        memory.unload_all_models = Mock()
        memory.soft_empty_cache = Mock()
        comfy = ModuleType("comfy")
        comfy.model_management = memory
        utils = ModuleType("comfy_execution.utils")
        utils.get_executing_context = lambda: SimpleNamespace(prompt_id="job", node_id="104")
        nodes = ModuleType("nodes")
        nodes.NODE_CLASS_MAPPINGS = dict.fromkeys(
            ("MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"), RegisteredNode)
        server = ModuleType("server")
        server.PromptServer = SimpleNamespace(instance=Mock(client_id="client"))
        modules = {"comfy": comfy, "comfy.model_management": memory,
                   "comfy_execution": ModuleType("comfy_execution"),
                   "comfy_execution.utils": utils, "nodes": nodes, "server": server}
        path = Path(__file__).resolve().parents[1] / "comfy_extensions/h3_generation_diagnostics/__init__.py"
        spec = importlib.util.spec_from_file_location("diagnostics_test", path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(module)
            clip, vae = Mock(), Mock()
            result = RegisteredNode.execute(clip=clip, vae=vae)
            self.assertEqual(result, (vae.encode.return_value, clip.tokenize.return_value,
                                      clip.encode_from_tokens_scheduled.return_value))
            events = [call.args[1] for call in server.PromptServer.instance.send_sync.call_args_list]
            self.assertEqual([event["state"] for event in events], ["started", "completed"] * 3)
            self.assertTrue(all(event["prompt_id"] == "job" and event["node"] == "104" for event in events))
            module.H3ReleaseBackendCache().release("nonce")
            memory.unload_all_models.assert_called_once()
            memory.soft_empty_cache.assert_called_once()

    def observer(self):
        observer = ProgressObserver.__new__(ProgressObserver)
        observer._state_lock = threading.Lock()
        observer._last_activity = 0
        observer._node = None
        observer._stage = ""
        observer._progress_key = None
        return observer

    def test_repeated_progress_does_not_hide_conditioning_stall(self):
        observer = self.observer()
        with patch("app.comfy_progress.time.monotonic", return_value=10):
            observer._record("104", "文本编码", ("text", "started"))
        with patch("app.comfy_progress.time.monotonic", return_value=611):
            observer._record("104", "文本编码", ("text", "started"))
            self.assertIn("文本编码", observer.stalled_stage())

    def test_real_stage_change_resets_timer_and_depth_sampling_has_long_budget(self):
        observer = self.observer()
        with patch("app.comfy_progress.time.monotonic", return_value=10):
            observer._record("104", "参考图", ("image", 1))
        with patch("app.comfy_progress.time.monotonic", return_value=500):
            observer._record("104", "文本编码", ("text", "started"))
        with patch("app.comfy_progress.time.monotonic", return_value=700):
            self.assertIsNone(observer.stalled_stage())
            observer._record("14", "采样", ("progress", 1, 20))
        with patch("app.comfy_progress.time.monotonic", return_value=2600):
            self.assertIsNone(observer.stalled_stage(other_seconds=5400))
            self.assertIsNotNone(observer.stalled_stage())

    def test_stalled_prompt_is_interrupted_before_executor_returns(self):
        client = ComfyClient()
        client.ensure_running = Mock()
        client._ensure_generation_budget = Mock()
        client.check_h3_nodes = Mock(return_value={"ok": True})
        client._post_json = Mock(return_value={"prompt_id": "stalled"})
        client._get_json = Mock(return_value={})
        client._abort_stalled_prompt = Mock()
        observer = Mock()
        observer.stalled_stage.return_value = "节点 104 / 文本编码无进展"
        with patch("app.comfy_progress.ProgressObserver", return_value=observer):
            with self.assertRaisesRegex(ComfyError, "执行停滞"):
                client.run_prompt({}, on_progress=Mock())
        client._abort_stalled_prompt.assert_called_once_with("stalled")
        observer.close.assert_called_once()

    def test_unresponsive_backend_has_separate_timeout(self):
        client = ComfyClient()
        client.ensure_running = Mock()
        client._ensure_generation_budget = Mock()
        client.check_h3_nodes = Mock(return_value={"ok": True})
        client._post_json = Mock(return_value={"prompt_id": "offline"})
        client._get_json = Mock(side_effect=[OSError("offline"), {}])
        client._abort_stalled_prompt = Mock()
        with patch("app.comfy_client.time.monotonic", side_effect=[0, 0, 121]), \
                patch("app.comfy_client.time.sleep"):
            with self.assertRaisesRegex(ComfyError, "120 秒没有响应"):
                client.run_prompt({})
        client._abort_stalled_prompt.assert_called_once_with("offline")

    def test_completion_during_stall_recovery_keeps_successful_output(self):
        client = ComfyClient()
        client.ensure_running = Mock()
        client._ensure_generation_budget = Mock()
        client.check_h3_nodes = Mock(return_value={"ok": True})
        client._post_json = Mock(return_value={"prompt_id": "finished"})
        client._get_json = Mock(return_value={"finished": {"status": {"status_str": "success"}}})
        client._abort_stalled_prompt = Mock()
        client._copy_latest_video = Mock(return_value=Path("finished.mp4"))
        observer = Mock()
        observer.stalled_stage.return_value = "stale"
        with patch("app.comfy_progress.ProgressObserver", return_value=observer):
            self.assertEqual(client.run_prompt({}, on_progress=Mock()), Path("finished.mp4"))

    def test_cache_timeout_recovers_before_returning_error(self):
        client = ComfyClient()
        client._get_json = Mock(return_value={})
        client._post_json = Mock(return_value={"prompt_id": "cleanup"})
        client._abort_stalled_prompt = Mock()
        with patch("app.comfy_client.time.monotonic", side_effect=[0, 0, 61]), \
                patch("app.comfy_client.time.sleep"):
            with self.assertRaisesRegex(ComfyError, "清理超时"):
                client.release_cache_between_jobs()
        client._abort_stalled_prompt.assert_called_once_with("cleanup")

    def test_failed_cancel_restarts_only_exclusive_backend(self):
        client = ComfyClient()
        client.cancel_prompt = Mock()
        client._get_json = Mock(return_value={"queue_running": [[0, "stalled"]]})
        client._stop_exclusive_local_backend = Mock()
        client.ensure_running = Mock()
        with patch("app.comfy_client.time.monotonic", side_effect=[0, 0, 31]), \
                patch("app.comfy_client.time.sleep"):
            client._abort_stalled_prompt("stalled")
        client._stop_exclusive_local_backend.assert_called_once()
        client.ensure_running.assert_called_once()

    def test_other_comfy_prompts_prevent_process_restart(self):
        client = ComfyClient()
        client.cancel_prompt = Mock()
        client._get_json = Mock(return_value={"queue_running": [[0, "stalled"]],
                                              "queue_pending": [[1, "foreign"]]})
        client._stop_exclusive_local_backend = Mock()
        with patch("app.comfy_client.time.monotonic", side_effect=[0, 0, 31]), \
                patch("app.comfy_client.time.sleep"):
            with self.assertRaisesRegex(ComfyError, "其他任务"):
                client._abort_stalled_prompt("stalled")
        client._stop_exclusive_local_backend.assert_not_called()

    def test_targeted_cancel_completes_without_restart(self):
        client = ComfyClient()
        client.cancel_prompt = Mock()
        client._get_json = Mock(return_value={"queue_running": []})
        client._stop_exclusive_local_backend = Mock()
        client._abort_stalled_prompt("stalled")
        client.cancel_prompt.assert_called_once_with("stalled")
        client._stop_exclusive_local_backend.assert_not_called()

    def test_remote_backend_is_never_terminated_locally(self):
        with patch("app.comfy_client.COMFY_HOST", "10.0.0.8"):
            with self.assertRaisesRegex(ComfyError, "远端"):
                ComfyClient()._stop_exclusive_local_backend()

    def test_listener_from_other_project_is_never_terminated(self):
        process = Mock()
        process.cmdline.return_value = ["python.exe", "G:/other/main.py"]
        connection = SimpleNamespace(pid=999, status="LISTEN", laddr=SimpleNamespace(port=8188))
        with patch("app.comfy_client.psutil.net_connections", return_value=[connection]), \
                patch("app.comfy_client.COMFY_PORT", 8188), \
                patch("app.comfy_client.psutil.Process", return_value=process):
            with self.assertRaisesRegex(ComfyError, "其他程序"):
                ComfyClient()._stop_exclusive_local_backend()
        process.terminate.assert_not_called()

    def test_cache_cleanup_waits_for_success_and_rejects_busy_backend(self):
        client = ComfyClient()
        client._post_json = Mock(return_value={"prompt_id": "cleanup"})
        client._get_json = Mock(side_effect=[{}, {}, {"cleanup": {"status": {"status_str": "success"}}}])
        with patch("app.comfy_client.time.sleep") as sleep:
            self.assertTrue(client.release_cache_between_jobs()["ok"])
        sleep.assert_called_once_with(0.2)
        client._get_json = Mock(return_value={"queue_running": [[0, "foreign"]]})
        with self.assertRaisesRegex(ComfyError, "尚有任务"):
            client.release_cache_between_jobs()
        self.assertEqual(client._post_json.call_count, 1)

    def test_successful_videos_retain_models_even_with_legacy_cleanup_enabled(self):
        manager = JobManager.__new__(JobManager)
        manager._lock = threading.Lock()
        manager._jobs = {key: Job(id=key, acceleration_mode="standard") for key in ("first", "second")}
        manager._prompt_ids = {}
        manager._store = Mock()
        manager._library = Mock()
        manager._comfy = Mock()
        events = []
        def run(prompt, **kwargs):
            events.append("run")
            kwargs["on_submitted"]("prompt")
            return Path("video.mp4")
        manager._comfy.run_prompt.side_effect = run
        manager._comfy.release_cache_between_jobs.side_effect = lambda: events.append("cleanup")
        request = replace(sanitize_request({
            "prompt": "Lake", "resolution": "0.2MP 16:9 - 608x352", "duration": 2,
        }), memory_chunk_rows=2048)
        manager._comfy.probe.return_value = {"ready": True}
        with tempfile.TemporaryDirectory() as directory, \
                patch("app.config.OUTPUT_DIR", Path(directory)), \
                patch("app.jobs.free_gpu_cache_after_task", return_value=True), \
                patch("app.jobs.promote_generated_video", return_value=Path("video.mp4")):
            for key in ("first", "second"):
                manager._run_locked(key, build_prompt(request, acceleration_mode="standard"), request)
                self.assertEqual(manager._jobs[key].status, "done")
            self.assertTrue((Path(directory) / "runtime/video-model-resident.json").exists())
        self.assertEqual(events, ["run", "run"])
        manager._comfy.free_memory.assert_not_called()
        manager._comfy.release_models_for_switch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
