"""透明背景缺失、损坏、并发与失败恢复；不用用户模型或真实网络。"""
import copy
import hashlib
import json
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from app import image_background_runtime as runtime
from scripts.installer import check_h3_release as release

ROOT = Path(__file__).resolve().parents[1]


class BackgroundRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'scripts').mkdir()
        self.manifest = copy.deepcopy(runtime.load_dependency_manifest(ROOT))
        self.content = {f'python/{name}/__init__.py': name.encode() for name in
                        ('timm', 'transformers', 'einops', 'safetensors', 'tokenizers', 'numpy', 'PIL', 'kornia', 'kornia_rs')}
        self.archive = self.root / 'dependencies.zip'
        with ZipFile(self.archive, 'w') as archive:
            for name, data in self.content.items():
                archive.writestr(name, data)
        self.manifest['archive'].update(
            files={name: hashlib.sha256(data).hexdigest() for name, data in self.content.items()},
            size=self.archive.stat().st_size, sha256=release.sha256(self.archive),
        )
        self.save()
        shutil.copy2(ROOT / 'scripts/qwen21-background-model.json', self.root / 'scripts')
        self.download = self.enterContext(patch.object(runtime, 'download_verified', return_value=self.archive))

    def save(self):
        (self.root / runtime.DEPENDENCY_MANIFEST).write_text(json.dumps(self.manifest), encoding='utf-8')

    def test_missing_installs_then_valid_files_reuse_without_download(self):
        target = runtime.prepare_dependencies(self.root)
        self.assertEqual((target / 'timm/__init__.py').read_bytes(), b'timm')
        self.assertEqual(runtime.prepare_dependencies(self.root), target)
        self.assertEqual(self.download.call_count, 1)

    def test_same_size_corruption_is_repaired(self):
        target = runtime.prepare_dependencies(self.root)
        (target / 'timm/__init__.py').write_bytes(b'xxxx')
        runtime.prepare_dependencies(self.root)
        self.assertEqual((target / 'timm/__init__.py').read_bytes(), b'timm')
        self.assertEqual(self.download.call_count, 2)

    def test_corrupt_archive_contents_never_install_partial_dependencies(self):
        with ZipFile(self.archive, 'w') as archive:
            for name in self.content:
                archive.writestr(name, b'bad')
        with self.assertRaisesRegex(ValueError, '校验失败'):
            runtime.prepare_dependencies(self.root)
        self.assertFalse(list(self.root.glob('outputs/runtime/image-background-python/*/timm/__init__.py')))

    def test_simultaneous_first_use_downloads_once(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            targets = list(pool.map(lambda _: runtime.prepare_dependencies(self.root), range(4)))
        self.assertEqual(len(set(targets)), 1)
        self.assertEqual(self.download.call_count, 1)

    def test_download_failure_is_retryable(self):
        self.download.side_effect = OSError('offline')
        with self.assertRaisesRegex(OSError, 'offline'):
            runtime.prepare_dependencies(self.root)
        self.download.side_effect = None
        self.assertTrue((runtime.prepare_dependencies(self.root) / 'timm/__init__.py').is_file())

    def test_incomplete_or_unsafe_manifest_is_rejected(self):
        del self.manifest['archive']['files']['python/timm/__init__.py']
        self.save()
        with self.assertRaisesRegex(ValueError, '遗漏必要'):
            runtime.prepare_dependencies(self.root)
        self.download.assert_not_called()

    def test_background_cannot_replace_torch(self):
        self.manifest['archive']['files']['python/torch/__init__.py'] = '0' * 64
        self.save()
        with self.assertRaisesRegex(ValueError, '替换 PyTorch'):
            runtime.prepare_dependencies(self.root)

    def test_model_uses_only_pinned_modelscope_sources(self):
        model = runtime.load_model_manifest(self.root)
        for spec in model['files'].values():
            self.assertIn('/resolve/5c2399de359fbc94426cfe765d653c8f091e203a/', spec['urls'][0])
        model['files']['config.json']['urls'] = ['https://hf-mirror.com/example']
        (self.root / 'scripts/qwen21-background-model.json').write_text(json.dumps(model), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '魔塔'):
            runtime.prepare_model(self.root)

    def test_model_reuses_valid_shared_files_then_repairs_corruption(self):
        manifest = runtime.load_model_manifest(self.root)
        shared = self.root / 'models/clone/person-mask/quality-birefnet'
        shared.mkdir(parents=True)
        for name, spec in manifest['files'].items():
            data = name.encode()
            (shared / name).write_bytes(data)
            spec.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
        (self.root / 'scripts/qwen21-background-model.json').write_text(json.dumps(manifest), encoding='utf-8')
        target = runtime.prepare_model(self.root)
        self.download.assert_not_called()
        (target / 'birefnet.py').write_bytes(b'corrupt')
        runtime.prepare_model(self.root)
        self.assertEqual((target / 'birefnet.py').read_bytes(), b'birefnet.py')
        self.download.assert_not_called()


if __name__ == '__main__':
    unittest.main()
