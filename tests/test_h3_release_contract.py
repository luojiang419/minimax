"""防止后续版本丢失自动补齐、发布增量清单或漏传魔塔依赖。"""
import copy
import hashlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import build_h3_dependencies as builder
from scripts.installer import check_h3_release as release
from scripts.installer.release_features import FEATURE_FILES, payload_snapshot

ROOT = Path(__file__).resolve().parents[1]


class H3ReleaseContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for relative in tuple(set(payload_snapshot(ROOT))) + FEATURE_FILES + release.BOOTSTRAP_FILES + release.DESKTOP_FILES + release.SHOT_CLIENT_FILES + release.NODE_CLIENT_FILES + release.UPGRADE_FILES + (
                'scripts/installer/workbench-upgrade.iss', 'scripts/installer/h3-bootstrap-files.iss',
                'desktop-workbench/src-tauri/tauri.conf.json'):
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, target)
        shutil.copytree(ROOT / 'app/workflow_resources', self.root / 'app/workflow_resources', dirs_exist_ok=True)
        self.manifest = json.loads(release.manifest_path(self.root).read_text(encoding='utf-8'))

    def save_manifest(self):
        release.manifest_path(self.root).write_text(json.dumps(self.manifest), encoding='utf-8')

    def test_current_source_preserves_complete_cross_version_contract(self):
        result = release.validate_source(self.root)
        self.assertTrue(result['complete_snapshot'])
        self.assertTrue(set(release.BOOTSTRAP_FILES).issubset(result['bootstrap_sha256']))
        self.assertIn('app/workflow_resources/moodyMossPromptWriting_v40.txt', result['bootstrap_sha256'])
        self.assertEqual(set(result['node_client_sources_sha256']),set(release.NODE_CLIENT_FILES))

    def test_upgrade_cannot_omit_backend_exit_guard(self):
        script = self.root / 'scripts/installer/workbench-upgrade.iss'
        script.write_text(script.read_text(encoding='utf-8').replace('-ServiceInspector "', ''), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '后台退出检查'):
            release.validate_source(self.root)

    def test_upgrade_startup_recovery_cannot_disappear(self):
        main = self.root / release.DESKTOP_FILES[0]
        main.write_text(main.read_text(encoding='utf-8').replace('service_upgrade::pending(', 'removed_pending('), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '自动恢复'):
            release.validate_source(self.root)

    def test_upgrade_tools_cannot_change_after_build(self):
        for name in release.UPGRADE_FILES:
            with self.subTest(name=name):
                receipt, installer = self.receipt()
                source = self.root / name
                source.write_bytes(source.read_bytes() + b'\n# different revision\n')
                with self.assertRaisesRegex(ValueError, 'upgrade_sources_sha256'):
                    release.check_receipt(self.root, receipt, installer)

    def test_node_progress_sources_and_shared_rules_cannot_disappear_from_upgrade(self):
        script=self.root/'scripts/installer/h3-bootstrap-files.iss'
        script.write_text('\n'.join(line for line in script.read_text(encoding='utf-8').splitlines() if 'user-intent.json' not in line),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'升级包遗漏'):
            release.validate_source(self.root)

    def test_node_progress_changed_after_build_requires_new_receipt(self):
        receipt,installer=self.receipt()
        module=self.root/'desktop-workbench/src/remote-tasks.js'
        module.write_text(module.read_text(encoding='utf-8')+'\n// another revision\n',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'node_client_sources_sha256'):
            release.check_receipt(self.root,receipt,installer)

    def test_camera_guide_cannot_disappear_or_change_after_build(self):
        receipt,installer=self.receipt()
        module=self.root/'app/camera_guide.py'
        module.write_text(module.read_text(encoding='utf-8')+'\n# new camera constraints\n',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'构建后'):
            release.check_receipt(self.root,receipt,installer)
        module.unlink()
        with self.assertRaisesRegex(ValueError,'camera_guide.py'):
            release.validate_source(self.root)

    def test_web_progress_modules_must_be_packaged_recursively(self):
        script=self.root/'scripts/installer/workbench-upgrade.iss'
        script.write_text('\n'.join(line for line in script.read_text(encoding='utf-8').splitlines() if '{#ProjectRoot}\\web\\*' not in line),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'递归携带Web'):
            release.validate_source(self.root)

    def test_shot_manifest_must_be_complete_and_generated_client_must_match(self):
        path=self.root/'scripts/shot-dependencies.json'
        original=path.read_bytes();value=json.loads(original)
        del value['assets']['wasm'];path.write_text(json.dumps(value),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'完整模型'):
            release.validate_source(self.root)
        path.write_bytes(original)
        client=self.root/'desktop-workbench/src/shot-model-manifest.js'
        client.write_text('old release only contains one model',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'客户端清单'):
            release.validate_source(self.root)

    def test_shot_bootstrap_cannot_be_omitted_or_changed_after_build(self):
        receipt,installer=self.receipt()
        manifest=self.root/'scripts/shot-dependencies.json'
        manifest.write_text(manifest.read_text(encoding='utf-8')+'\n',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'构建后'):
            release.check_receipt(self.root,receipt,installer)
        shutil.copy2(ROOT/'scripts/shot-dependencies.json',manifest)
        path=self.root/'scripts/installer/h3-bootstrap-files.iss'
        path.write_text('\n'.join(line for line in path.read_text(encoding='utf-8').splitlines() if 'shot-dependencies.json' not in line),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'升级包遗漏'):
            release.validate_source(self.root)

    def test_shot_large_runtime_cannot_enter_lightweight_web_resources(self):
        path=self.root/'web/clone-center/vendor/ort'
        path.mkdir(parents=True, exist_ok=True)
        (path/'runtime.wasm').write_bytes(b'not allowed in light upgrade')
        with self.assertRaisesRegex(ValueError,'不得夹带'):
            release.validate_source(self.root)

    def test_delta_snapshot_is_rejected(self):
        del self.manifest['nodes']['files']['custom_nodes/H3-Optimizations/h3_optimizations/aimdo_limiter.py']
        with self.assertRaisesRegex(ValueError, '不是完整快照'):
            release.validate_manifest(self.manifest)

    def test_clean_043_core_cannot_depend_on_existing_installation_files(self):
        for name in release.CORE_043_REQUIRED:
            with self.subTest(name=name):
                manifest = copy.deepcopy(self.manifest)
                manifest['comfy_version'] = '0.43.0'
                manifest['backend']['files'].pop(name, None)
                with self.assertRaisesRegex(ValueError, '不是完整快照'):
                    release.validate_manifest(manifest)

    def test_turing_patch_cannot_disappear_from_either_snapshot(self):
        for name in ('h3-dependencies.json', 'qwen21-dependencies.json'):
            target = self.root / 'scripts' / name
            original = target.read_bytes()
            value = json.loads(original)
            from scripts.apply_h3_turing_compat import PATCHES
            value['nodes']['files'][next(iter(PATCHES))] = '0' * 64
            target.write_text(json.dumps(value), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'RTX 20'):
                release.validate_source(self.root)
            target.write_bytes(original)

    def test_mutable_or_previous_installer_url_is_rejected(self):
        self.manifest['nodes']['urls'] = ['https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json']
        with self.assertRaisesRegex(ValueError, '固定版本'):
            release.validate_manifest(self.manifest)

    def test_removing_bootstrap_file_fails_build(self):
        (self.root / 'app/h3_dependencies.py').unlink()
        with self.assertRaisesRegex(ValueError, '缺少跨版本'):
            release.validate_source(self.root)

    def test_h3_models_require_complete_catalog_and_execution_hook(self):
        manifest = self.root / 'scripts/h3-models.json'
        value = json.loads(manifest.read_text(encoding='utf-8'))
        value['models'].pop(next(iter(value['models'])))
        manifest.write_text(json.dumps(value), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '完整的基础权重快照'):
            release.validate_source(self.root)
        shutil.copy2(ROOT / 'scripts/h3-models.json', manifest)
        client = self.root / 'app/comfy_client.py'
        client.write_text(client.read_text(encoding='utf-8').replace('self.prepare_h3_models(', 'self.missing_h3_models('), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '基础模型检查'):
            release.validate_source(self.root)

    def test_h3_model_manifest_must_ship_in_upgrade(self):
        path = self.root / 'scripts/installer/h3-bootstrap-files.iss'
        path.write_text('\n'.join(line for line in path.read_text(encoding='utf-8').splitlines()
                                  if 'h3-models.json' not in line), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '升级包遗漏'):
            release.validate_source(self.root)

    def test_official_image_prompt_templates_are_required_in_recursive_upgrade(self):
        path=self.root/'scripts/installer/h3-bootstrap-files.iss'
        path.write_text(path.read_text(encoding='utf-8').replace(
            'qwen-image21"; Flags: ignoreversion recursesubdirs',
            'qwen-image21"; Flags: ignoreversion'),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'递归携带Qwen'):
            release.validate_source(self.root)

    def test_background_files_must_be_in_upgrade_and_fresh_stage(self):
        path = self.root / 'scripts/installer/h3-bootstrap-files.iss'
        text = path.read_text(encoding='utf-8')
        path.write_text('\n'.join(line for line in text.splitlines() if 'qwen21-background-model.json' not in line), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '升级包遗漏'):
            release.validate_source(self.root)

    def test_background_model_missing_or_wrong_hash_blocks_public_release(self):
        with patch.object(release, 'verify_remote', return_value={'archive_verified': True}), \
                patch.object(release, 'verify_remote_asset', side_effect=ValueError('SHA-256 不符')), \
                self.assertRaisesRegex(ValueError, 'SHA-256'):
            release.verify_background(self.root)

    def test_removing_startup_hook_fails_build(self):
        path = self.root / 'app/server.py'
        path.write_text(path.read_text(encoding='utf-8').replace('jobs._comfy.request_dependency_prepare()', 'pass'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Web 启动入口'):
            release.validate_source(self.root)

    def test_removing_installer_bootstrap_include_fails_build(self):
        path = self.root / 'scripts/installer/workbench-upgrade.iss'
        path.write_text(path.read_text(encoding='utf-8').replace('#include "h3-bootstrap-files.iss"', ''), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '固定引导文件'):
            release.validate_source(self.root)

    def test_bundling_large_dependencies_fails_lightweight_build(self):
        path = self.root / 'scripts/installer/h3-bootstrap-files.iss'
        with path.open('a', encoding='utf-8') as stream:
            stream.write('\nSource: "{#ProjectRoot}\\release\\h3-nodes.zip"; DestDir: "{app}"\n')
        with self.assertRaisesRegex(ValueError, '不得包含大型依赖'):
            release.validate_source(self.root)

    def test_old_reused_runtime_stage_cannot_omit_bootstrap(self):
        stage = self.root / 'stage'
        with self.assertRaisesRegex(ValueError, '暂存目录'):
            release.validate_source(self.root, stage)

    def receipt(self):
        installer = self.root / 'setup.exe'
        installer.write_bytes(b'installer')
        result = release.validate_source(self.root)
        result['installer'] = {'name': installer.name, 'size': installer.stat().st_size, 'sha256': release.sha256(installer)}
        receipt = self.root / 'receipt.json'
        receipt.write_text(json.dumps(result), encoding='utf-8')
        return receipt, installer

    def test_receipt_binds_installer_and_exact_dependency_snapshot(self):
        receipt, installer = self.receipt()
        release.check_receipt(self.root, receipt, installer)
        self.manifest['packages']['comfy-kitchen'] = 'new-version'
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, '构建后'):
            release.check_receipt(self.root, receipt, installer)

    def test_installer_cannot_be_swapped_after_receipt(self):
        receipt, installer = self.receipt()
        installer.write_bytes(b'different installer')
        with self.assertRaisesRegex(ValueError, '安装包与'):
            release.check_receipt(self.root, receipt, installer)

    def test_installer_script_changes_require_rebuild(self):
        receipt, installer = self.receipt()
        script = self.root / 'scripts/installer/workbench-upgrade.iss'
        with script.open('a', encoding='utf-8') as stream:
            stream.write('\n; changed installer\n')
        with self.assertRaisesRegex(ValueError, '构建后 installer_sources_sha256'):
            release.check_receipt(self.root, receipt, installer)

    def test_missing_writable_background_directory_blocks_build(self):
        script = self.root / 'scripts/installer/workbench-upgrade.iss'
        text = script.read_text(encoding='utf-8')
        script.write_text('\n'.join(line for line in text.splitlines() if 'models\\image-background' not in line), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '写入权限'):
            release.validate_source(self.root)

    def test_old_auxiliary_runtime_cannot_erase_source_restore_guard(self):
        path = self.root / release.DESKTOP_FILES[0]
        path.write_text(path.read_text(encoding='utf-8').replace('snapshot.verify_and_cleanup(&root)?;', ''), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '源码恢复保护'):
            release.validate_source(self.root)

    def test_published_dependencies_are_reused_without_upload(self):
        with patch.object(release, '_remote_manifest', return_value=self.manifest), \
                patch.object(release, 'verify_remote', return_value={'verified': True}) as verify, \
                patch.object(release.subprocess, 'run') as upload:
            result = release.publish_dependencies(self.root, self.root / 'no-local-bundles', 'jiangjiang419/minimaxh3')
        verify.assert_called_once_with(self.manifest)
        upload.assert_not_called()
        self.assertTrue(result['verified'])

    def test_published_version_cannot_be_overwritten(self):
        changed = copy.deepcopy(self.manifest)
        changed['nodes']['sha256'] = '0' * 64
        with patch.object(release, '_remote_manifest', return_value=changed), patch.object(release.subprocess, 'run') as upload:
            with self.assertRaisesRegex(ValueError, '禁止覆盖'):
                release.publish_dependencies(self.root, self.root, 'jiangjiang419/minimaxh3')
        upload.assert_not_called()

    def test_missing_local_archive_never_uploads_half_a_release(self):
        with patch.object(release, '_remote_manifest', return_value=None), patch.object(release.subprocess, 'run') as upload:
            with self.assertRaisesRegex(ValueError, '待上传依赖缺失'):
                release.publish_dependencies(self.root, self.root, 'jiangjiang419/minimaxh3')
        upload.assert_not_called()

    def test_partial_upload_resumes_and_manifest_is_published_last(self):
        for key in ('nodes', 'backend'):
            spec = self.manifest[key]
            filename = spec['urls'][0].rsplit('/', 1)[1]
            data = key.encode()
            (self.root / filename).write_bytes(data)
            spec.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
        self.save_manifest()
        with patch.object(release, '_remote_manifest', return_value=None), \
                patch.object(release, 'verify_remote_asset', side_effect=[False, True]), \
                patch.object(release, 'verify_remote', return_value={'verified': True}), \
                patch.object(release.subprocess, 'run') as upload:
            release.publish_dependencies(self.root, self.root, 'jiangjiang419/minimaxh3')
        self.assertEqual(upload.call_count, 2)
        self.assertTrue(upload.call_args_list[0].args[0][4].endswith('/h3-nodes.zip'))
        self.assertTrue(upload.call_args_list[1].args[0][4].endswith('/manifest.json'))

    def test_bad_public_archive_is_detected(self):
        with patch.object(release, '_request', return_value=io.BytesIO(b'wrong bytes')):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                release.verify_remote_asset({'urls': ['https://example.invalid'], 'size': 11, 'sha256': '0' * 64})

    def test_publish_entry_checks_dependencies_before_any_application_upload(self):
        script = (ROOT / 'scripts/installer/publish_modelscope_update.ps1').read_text(encoding='utf-8')
        # Linux分支在前面独立验证依赖；这些断言仅约束Windows安装包分支。
        script = script[script.index('if (-not $OutputPath) { $OutputPath = Join-Path $Root'):]
        self.assertLess(script.index('--receipt'), script.index('publish_h3_dependencies.ps1'))
        self.assertLess(script.index('publish_h3_dependencies.ps1'), script.index('& modelscope upload'))
        self.assertLess(script.index('-Feature shot'),script.index('& modelscope upload'))
        self.assertLess(script.index('Invoke-WebRequest'), script.index('& modelscope upload $RepoId $ManifestPath'))
        self.assertLess(script.index('publish_assistant_gpu_runtime.py'), script.index('& git push origin HEAD:master'))
        self.assertLess(script.index('Invoke-WebRequest'), script.index('& git -C $checkout push origin HEAD:master'))
        self.assertIn('$PublicSize -ne $ActualSize -or $PublicHash -ne $ActualHash', script)
        build = (ROOT / 'scripts/installer/build_workbench.ps1').read_text(encoding='utf-8')
        self.assertLess(build.index('check_h3_release.py'), build.index('npm.cmd run build'))
        self.assertIn('h3-build-receipt.json', build)

    def test_dependency_builder_keeps_dependency_version_separate_from_package_versions(self):
        comfy = self.root / 'vendor/ComfyUI'
        plugin = comfy / 'custom_nodes/H3-Optimizations'
        plugin.mkdir(parents=True)
        gguf = comfy / 'custom_nodes/ComfyUI-GGUF'
        gguf.mkdir(parents=True)
        (gguf / '__init__.py').write_text('# verified GGUF node')
        kj = comfy / 'custom_nodes/ComfyUI-KJNodes'
        kj.mkdir(parents=True)
        (kj / '__init__.py').write_text('# SageAttention registry')
        (plugin / '.minimax-commit').write_text(builder.H3_COMMIT)
        (comfy / 'comfyui_version.py').write_text(f'__version__ = "{builder.COMFY_VERSION}"')
        for relative in ('comfy/ldm/minimax/model.py', 'comfy/model_detection.py'):
            source = comfy / relative
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text('# gate_compress compatibility snapshot')
        output = self.root / 'new-bundles'
        manifest = self.root / 'new-manifest.json'
        with patch.object(builder, 'ROOT', self.root), \
                patch.object(builder, 'validate_compat_source'), \
                patch.object(builder.sys, 'platform', 'win32'), \
                patch.object(builder.sys, 'version_info', (3, 12, 0)), \
                patch.object(builder.platform, 'machine', return_value='AMD64'), \
                patch.object(builder.metadata, 'distributions', return_value=[
                    SimpleNamespace(metadata={'Name': name}, version=version, files=[])
                    for name, version in builder.PACKAGES.items()]), \
                patch.object(builder, 'make_archive', return_value={'files': {}}) as archive:
            builder.main(output, manifest, 'future-2', 'owner/repo')
        self.assertEqual(json.loads(manifest.read_text())['version'], 'future-2')
        self.assertTrue(all(call.args[3:] == ('future-2', 'owner/repo') for call in archive.call_args_list))
