from __future__ import annotations

import subprocess
import threading
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.comfy_client import ComfyClient, ComfyError
from app.process_lock import InterProcessLock


class ComfySingleInstanceTests(unittest.TestCase):
    def setUp(self) -> None:
        # 本组只验证进程归属和启动锁；依赖安装在独立恢复测试覆盖。
        self.dependencies = patch.object(ComfyClient, "_prepare_dependencies")
        self.dependencies.start()
        self.addCleanup(self.dependencies.stop)

    def test_background_start_is_idempotent_while_running(self) -> None:
        client = ComfyClient()
        release = threading.Event()

        def ensure_running() -> None:
            release.wait(timeout=1)

        with (
            patch.object(client, "ensure_running", side_effect=ensure_running) as ensure,
            patch.object(client, "check_h3_nodes", return_value={"ok": True, "missing": []}),
        ):
            first = client.request_start()
            second = client.request_start()
            self.assertEqual(first["attempt"], second["attempt"])
            self.assertEqual(second["state"], "starting")
            release.set()
            client._startup_future.result(timeout=1)

        ensure.assert_called_once_with()
        self.assertEqual(client.startup_status()["state"], "ready")

    def test_managed_node_uses_controller_without_spawning_competing_child(self) -> None:
        client=ComfyClient();control=MagicMock();client._managed_service=control
        control.status.return_value={'state':'ready','restarting':False}
        with patch('app.comfy_client.subprocess.Popen') as spawn:
            client.ensure_running();client.request_start();client.request_restart()
            client._stop_exclusive_local_backend();client.request_dependency_prepare()
            self.assertEqual(client.startup_status()['state'],'ready')
        control.ensure_running.assert_called_once()
        self.assertEqual([call.args[0] for call in control.request.call_args_list],['start','restart'])
        control.stop_for_repair.assert_called_once();spawn.assert_not_called()
        self.assertIsNone(client._dependency_future)

    def test_background_start_failure_is_reported_without_raising_to_caller(self) -> None:
        client = ComfyClient()
        with patch.object(client, "ensure_running", side_effect=ComfyError("port busy")):
            response = client.request_start()
            client._startup_future.result(timeout=1)

        self.assertEqual(response["state"], "starting")
        status = client.startup_status()
        self.assertEqual(status["state"], "failed")
        self.assertEqual(status["error"], "port busy")

    def test_interprocess_lock_serializes_callers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "comfy-start.lock"
            entered = []

            def hold_lock(name: str, delay: float) -> None:
                with InterProcessLock(path, timeout_seconds=1):
                    entered.append(name)
                    time.sleep(delay)

            first = threading.Thread(target=hold_lock, args=("first", 0.05))
            second = threading.Thread(target=hold_lock, args=("second", 0))
            first.start()
            time.sleep(0.01)
            second.start()
            first.join()
            second.join()

        self.assertEqual(entered, ["first", "second"])

    def test_existing_listener_is_never_restarted_when_health_check_times_out(self) -> None:
        client = ComfyClient()
        with (
            patch.object(client, "_is_ready", return_value=False),
            patch("app.comfy_client._is_tcp_port_in_use", return_value=True),
            patch("app.service_endpoints.owned_listener", return_value=True),
            patch.object(client, "_wait_until_ready", side_effect=ComfyError("busy")) as wait,
            patch("app.comfy_client.subprocess.Popen") as popen,
        ):
            with self.assertRaisesRegex(ComfyError, "busy"):
                client._ensure_running_locked()

        wait.assert_called_once_with()
        popen.assert_not_called()

    def test_live_owned_process_is_reused(self) -> None:
        client = ComfyClient()
        process = MagicMock(spec=subprocess.Popen)
        process.poll.return_value = None
        client._process = process
        with (
            patch.object(client, "_is_ready", return_value=False),
            patch.object(client, "_wait_until_ready") as wait,
            patch("app.comfy_client.subprocess.Popen") as popen,
        ):
            client._ensure_running_locked()

        wait.assert_called_once_with(process)
        popen.assert_not_called()

    def test_foreign_listener_after_selection_uses_new_port_for_child(self) -> None:
        client = ComfyClient()
        with (
            patch("app.comfy_client.COMFY_PORT", 51001),
            patch.object(client, "_is_ready", return_value=False),
            patch("app.comfy_client._is_tcp_port_in_use", return_value=True),
            patch("app.service_endpoints.owned_listener", return_value=False),
            patch("app.service_endpoints.select_comfy_port", return_value=51002),
            patch("app.service_endpoints.read_endpoints", return_value={"web_port": 51003}),
            patch("app.service_endpoints.save_endpoints") as save,
            patch("app.comfy_client._install_h3_diagnostics"),
            patch("app.comfy_client.open", MagicMock()),
            patch("app.comfy_client.subprocess.Popen") as popen,
            patch.object(client, "_wait_until_ready"),
        ):
            client._ensure_running_locked()
            command = popen.call_args.args[0]
            self.assertEqual(command[command.index("--port") + 1], "51002")
            self.assertTrue(client.base_url.endswith(":51002"))
            self.assertEqual(save.call_args.args[1:], (51003, 51002))

    def test_concurrent_calls_in_one_process_spawn_once(self) -> None:
        client = ComfyClient()
        ready = threading.Event()
        process = MagicMock(spec=subprocess.Popen)
        process.poll.return_value = None
        spawn_count = 0

        def is_ready() -> bool:
            return ready.is_set()

        def spawn(*args, **kwargs):
            nonlocal spawn_count
            spawn_count += 1
            return process

        def wait_until_ready(_process=None) -> None:
            time.sleep(0.02)
            ready.set()

        with (
            patch.object(client, "_is_ready", side_effect=is_ready),
            patch.object(client, "_wait_until_ready", side_effect=wait_until_ready),
            patch("app.comfy_client._is_tcp_port_in_use", return_value=False),
            patch("app.comfy_client.COMFY_DIR") as comfy_dir,
            patch("app.comfy_client.InterProcessLock"),
            patch("app.comfy_client.open", MagicMock()),
            patch("app.comfy_client.subprocess.Popen", side_effect=spawn),
            patch("app.comfy_client._install_h3_diagnostics"),
        ):
            comfy_dir.__truediv__.return_value.exists.return_value = True
            threads = [threading.Thread(target=client.ensure_running) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(spawn_count, 1)

    def test_foreign_comfy_api_is_not_adopted_even_when_health_would_pass(self) -> None:
        with patch("app.comfy_client.COMFY_PORT", 51001):
            client = ComfyClient()
            with (
                patch.object(client, "_is_ready", side_effect=lambda: client.base_url.endswith(":51001")),
                patch("app.comfy_client._is_tcp_port_in_use", side_effect=lambda _host, port: port == 51001),
                patch("app.service_endpoints.owned_listener", return_value=False),
                patch("app.service_endpoints.select_comfy_port", return_value=51002),
                patch("app.service_endpoints.read_endpoints", return_value={"web_port": 51003}),
                patch("app.service_endpoints.save_endpoints") as save,
                patch("app.comfy_client._install_h3_diagnostics"),
                patch("app.comfy_client.open", MagicMock()),
                patch("app.comfy_client.subprocess.Popen") as popen,
                patch.object(client, "_wait_until_ready"),
            ):
                client._ensure_running_locked()
                self.assertTrue(client.base_url.endswith(":51002"))
                command = popen.call_args.args[0]
                self.assertEqual(command[command.index("--port") + 1], "51002")
                save.assert_called_once()


if __name__ == "__main__":
    unittest.main()
