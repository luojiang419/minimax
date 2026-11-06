"""验证缺节点恢复、校验失败保护与普通/深度任务的独立依赖。"""
import hashlib
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from app.comfy_client import ComfyClient
from app.config import UNBOUNDED_SCHEDULER_NODE_CLASS
from app.h3_dependencies import backend_python_path, prepare_h3_dependencies


def digest(data):
    return hashlib.sha256(data).hexdigest()


class H3DependencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.comfy = self.root / "vendor/ComfyUI"
        self.comfy.mkdir(parents=True)
        (self.comfy / "main.py").write_text("original", encoding="utf-8")
        (self.comfy / "comfyui_version.py").write_text('__version__ = "0.33.4"', encoding="utf-8")
        (self.root / "scripts").mkdir()
        self.node_files = {"custom_nodes/H3-Optimizations/__init__.py": b"memory",
                           "custom_nodes/minimax_clone_depth_control/__init__.py": b"depth"}
        self.backend_files = {"comfy/main.py": b"new core", "comfy/comfyui_version.py": b'__version__ = "0.33.4"',
                              "python/comfy_kitchen/__init__.py": b"python deps"}
        self.manifest = {"schema": 1, "version": "test", "comfy_version": "0.33.4", "packages": {"comfy-kitchen": "0.2.31"}}
        for name, files in (("nodes", self.node_files), ("backend", self.backend_files)):
            archive = self.root / f"{name}.zip"
            with ZipFile(archive, "w") as bundle:
                for relative, data in files.items():
                    bundle.writestr(relative, data)
            self.manifest[name] = {"urls": ["https://example.invalid/" + name], "size": archive.stat().st_size,
                                   "sha256": digest(archive.read_bytes()), "files": {n: digest(d) for n, d in files.items()}}
        self.write_manifest()
        self.download = Mock(side_effect=lambda urls, target, spec, emit: self.root / ("nodes.zip" if spec == self.manifest["nodes"] else "backend.zip"))
        self.addCleanup(patch.stopall)
        patch("app.h3_dependencies.download_verified", self.download).start()
        patch("app.h3_dependencies.metadata.version", return_value="0.2.31").start()

    def write_manifest(self):
        (self.root / "scripts/h3-dependencies.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def prepare(self, **kw):
        return prepare_h3_dependencies(self.root, self.comfy, **kw)

    def test_missing_plugins_install_once_and_keep_user_files(self):
        model = self.comfy / "models/user.safetensors"
        model.parent.mkdir()
        model.write_bytes(b"keep")
        self.assertTrue(self.prepare())
        self.assertFalse(self.prepare())
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(model.read_bytes(), b"keep")
        self.assertEqual((self.comfy / "main.py").read_text(), "original")

    def add_vsa_node(self):
        name = "custom_nodes/minimax_fasth3_vsa/__init__.py"
        with ZipFile(self.root / "nodes.zip", "a") as bundle:
            bundle.writestr(name, b"vsa")
        self.manifest["nodes"]["files"][name] = digest(b"vsa")
        self.write_manifest()
        return self.comfy / name

    def test_regular_and_image_startup_leave_vsa_uninstalled_even_after_shared_repair(self):
        vsa = self.add_vsa_node()
        self.assertTrue(self.prepare())
        self.assertFalse(vsa.exists())
        self.download.reset_mock()
        self.assertFalse(self.prepare())
        self.download.assert_not_called()
        (self.root / "scripts/qwen21-dependencies.json").write_text(json.dumps(self.manifest))
        self.assertFalse(self.prepare(manifest_name="scripts/qwen21-dependencies.json"))
        self.download.assert_not_called()
        shared = self.comfy / next(iter(self.node_files))
        shared.write_bytes(b"broken")
        self.assertTrue(self.prepare())
        self.assertEqual(shared.read_bytes(), b"memory")
        self.assertFalse(vsa.exists())

    def test_vsa_is_restored_only_when_requested_and_reused_without_download(self):
        vsa = self.add_vsa_node()
        self.prepare()
        stop = Mock()
        self.assertTrue(self.prepare(include_vsa=True, before_install=stop))
        stop.assert_called_once()
        self.assertEqual(vsa.read_bytes(), b"vsa")
        self.download.reset_mock()
        self.assertFalse(self.prepare(include_vsa=True))
        self.download.assert_not_called()
        vsa.unlink()
        self.assertFalse(self.prepare())
        self.download.assert_not_called()

    def test_vsa_restore_preserves_busy_backend_and_rejects_corruption(self):
        vsa = self.add_vsa_node()
        self.prepare()
        stop = Mock(side_effect=RuntimeError("busy"))
        with self.assertRaisesRegex(RuntimeError, "busy"):
            self.prepare(include_vsa=True, before_install=stop)
        self.assertFalse(vsa.exists())
        with ZipFile(self.root / "nodes.zip", "w") as bundle:
            for name, data in self.node_files.items():
                bundle.writestr(name, data)
            bundle.writestr("custom_nodes/minimax_fasth3_vsa/__init__.py", b"corrupt")
        stop = Mock()
        with self.assertRaisesRegex(ValueError, "解压校验失败"):
            self.prepare(include_vsa=True, before_install=stop)
        stop.assert_not_called()
        self.assertFalse(vsa.exists())

    def test_direct_upgrade_from_old_workbench_needs_no_intermediate_version(self):
        config = self.root / 'config'
        config.mkdir()
        settings = config / 'control-panel-settings.json'
        settings.write_text('{"version":"0.4.1","user_setting":"keep"}', encoding='utf-8')
        # 只有最新版升级包带来的完整清单，没有上一版本补丁或安装凭据。
        self.assertTrue(self.prepare())
        for relative, data in self.node_files.items():
            self.assertEqual((self.comfy / relative).read_bytes(), data)
        self.assertEqual(json.loads(settings.read_text())['user_setting'], 'keep')

    def test_corrupt_plugin_is_repaired_from_verified_cache(self):
        self.prepare()
        target = self.comfy / next(iter(self.node_files))
        target.write_bytes(b"damaged")
        self.assertTrue(self.prepare())
        self.assertEqual(target.read_bytes(), b"memory")

    def test_corrupt_contents_do_not_modify_backend_or_stop_it(self):
        with ZipFile(self.root / "nodes.zip", "w") as bundle:
            bundle.writestr(next(iter(self.node_files)), b"bad content")
        stop = Mock()
        with self.assertRaisesRegex(ValueError, "解压校验失败"):
            self.prepare(before_install=stop)
        stop.assert_not_called()
        self.assertFalse((self.comfy / "custom_nodes").exists())

    def test_unsafe_archive_path_is_rejected(self):
        with ZipFile(self.root / "nodes.zip", "a") as bundle:
            bundle.writestr("../outside.py", b"bad")
        with self.assertRaisesRegex(ValueError, "非法路径"):
            self.prepare()
        self.assertFalse((self.comfy / "custom_nodes").exists())

    def test_busy_backend_is_not_modified(self):
        with self.assertRaisesRegex(RuntimeError, "busy"):
            self.prepare(before_install=Mock(side_effect=RuntimeError("busy")))
        self.assertFalse((self.comfy / "custom_nodes").exists())

    def test_concurrent_preparation_downloads_once(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            changed = list(pool.map(lambda _: self.prepare(), range(2)))
        self.assertEqual(sorted(changed), [False, True])
        self.assertEqual(self.download.call_count, 1)

    def test_old_core_gets_compatible_source_without_touching_models(self):
        (self.comfy / "comfyui_version.py").write_text('__version__ = "0.20.0"')
        self.prepare()
        self.assertEqual((self.comfy / "main.py").read_text(), "new core")
        self.assertEqual(self.download.call_count, 2)

    def test_missing_python_dependency_uses_isolated_overlay_and_repairs_corruption(self):
        with patch("app.h3_dependencies.metadata.version", return_value="old"):
            self.prepare()
        overlay = backend_python_path(self.root)
        self.assertIsNotNone(overlay)
        target = overlay / "comfy_kitchen/__init__.py"
        target.write_bytes(b"broken")
        self.assertTrue(self.prepare())
        self.assertEqual(target.read_bytes(), b"python deps")
        self.assertEqual((self.comfy / "main.py").read_text(), "original")

    def test_custom_comfy_path_is_never_changed(self):
        self.assertFalse(prepare_h3_dependencies(self.root, self.root / "other"))
        self.download.assert_not_called()

    def test_same_version_backport_and_missing_source_are_repaired_offline(self):
        self.manifest["backend_revision"] = "h3-0.33.4-qwen21.1"
        self.write_manifest()
        self.assertTrue(self.prepare())
        self.assertEqual((self.comfy / "main.py").read_text(), "new core")
        self.assertFalse(self.prepare())
        (self.comfy / "main.py").write_text("damaged")
        self.assertTrue(self.prepare())
        self.assertEqual((self.comfy / "main.py").read_text(), "new core")

    def test_newer_unknown_backend_is_not_silently_downgraded(self):
        self.manifest["backend_revision"] = "h3-0.33.4-qwen21.1"
        self.write_manifest()
        (self.comfy / "comfyui_version.py").write_text('__version__ = "0.37.0"')
        with self.assertRaisesRegex(RuntimeError, "停止自动覆盖"):
            self.prepare()
        self.download.assert_not_called()

    def test_bad_manifest_path_is_rejected(self):
        self.manifest["nodes"]["files"] = {"../outside.py": digest(b"bad")}
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "非法路径"):
            self.prepare()
        self.download.assert_not_called()


class H3NodeCheckTests(unittest.TestCase):
    def setUp(self):
        self.client = ComfyClient()
        self.addCleanup(self.client._startup_executor.shutdown)
        self.nodes = {name: {} for name in ("MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo", "UNETLoader",
                                           "CLIPLoader", "VAELoader", "VAEDecodeAudio", "CreateVideo", "SaveVideo",
                                           UNBOUNDED_SCHEDULER_NODE_CLASS, "H3MemoryOptimization", "H3AIMDOResidencyLimiter")}
        self.client._get_json = Mock(return_value=self.nodes)

    def test_normal_memory_generation_does_not_require_clone_node(self):
        result = self.client.check_h3_nodes(acceleration_mode="standard", nsfw_enabled=False, require_memory_optimization=True)
        self.assertTrue(result["ok"], result)

    def test_depth_generation_without_memory_optimization_still_checks_depth(self):
        result = self.client.check_h3_nodes(acceleration_mode="standard", nsfw_enabled=False, require_depth_control=True)
        self.assertEqual(result["missing"], ["MiniMaxCloneDepthControlApply"])

    def test_run_prompt_passes_separate_requirements(self):
        self.client.prepare_h3_models = Mock()
        self.client.ensure_running = Mock()
        self.client._ensure_generation_budget = Mock()
        self.client.check_h3_nodes = Mock(side_effect=RuntimeError("checked"))
        for depth in (False, True):
            graph = {"1": {"class_type": "H3MemoryOptimization"}}
            if depth:
                graph["2"] = {"class_type": "MiniMaxCloneDepthControlApply"}
            with self.assertRaisesRegex(RuntimeError, "checked"):
                self.client.run_prompt(graph, external_models={})
            args = self.client.check_h3_nodes.call_args.kwargs
            self.assertTrue(args["require_memory_optimization"])
            self.assertEqual(args["require_depth_control"], depth)

    def test_auto_preparation_does_not_start_gpu_backend(self):
        self.client._prepare_dependencies = Mock()
        self.client.ensure_running = Mock()
        self.client.request_dependency_prepare()
        self.client._dependency_future.result(timeout=2)
        self.client._prepare_dependencies.assert_called_once()
        self.client.ensure_running.assert_not_called()
        self.assertEqual(self.client.startup_status()["state"], "stopped")

    def test_installer_carries_manifest_and_allows_local_dependency_install(self):
        root = Path(__file__).resolve().parents[1]
        installer = (root / "scripts/installer/workbench-upgrade.iss").read_text(encoding="utf-8")
        bootstrap = (root / "scripts/installer/h3-bootstrap-files.iss").read_text(encoding="utf-8")
        self.assertIn('#include "h3-bootstrap-files.iss"', installer)
        self.assertIn('scripts\\h3-dependencies.json', bootstrap)
        self.assertIn('third_party\\h3-fun-control', installer)
        self.assertIn('Name: "{app}\\vendor\\ComfyUI"; Permissions: users-modify; Check: HasLocalComfy', installer)

    def test_busy_live_backend_prevents_dependency_replacement(self):
        def install(root, comfy, emit, before_install):
            before_install()
        with patch('app.h3_dependencies.prepare_h3_dependencies', side_effect=install), \
                patch('app.comfy_client._is_tcp_port_in_use', return_value=True), \
                patch.object(self.client, '_stop_exclusive_local_backend') as stop:
            self.client._get_json.return_value = {'queue_running': [[0, 'other-job']]}
            with self.assertRaisesRegex(RuntimeError, '仍有任务'):
                self.client._prepare_dependencies()
            stop.assert_not_called()
        self.assertFalse(self.client._dependencies_prepared)

    def test_dependencies_are_checked_before_reusing_live_backend(self):
        calls = []
        with patch.object(self.client, '_prepare_dependencies', side_effect=lambda: calls.append('prepare')), \
                patch.object(self.client, '_is_ready', side_effect=lambda: calls.append('probe') or True):
            self.client.ensure_running()
        self.assertEqual(calls, ['prepare', 'probe'])

    def test_remote_backend_does_not_install_local_dependencies(self):
        with patch('app.comfy_client.COMFY_HOST', '192.0.2.1'), \
                patch('app.h3_dependencies.prepare_h3_dependencies') as prepare:
            self.client._prepare_dependencies()
        prepare.assert_not_called()
