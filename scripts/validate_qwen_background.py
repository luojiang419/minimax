"""在全新目录真实下载、修复资源，并用仅有配套 torch 的环境验证透明 PNG。"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def minimal_base(site: Path, target: Path, overlay_packages: dict) -> list[str]:
    """只链接工作台基础 torch/vision 及其闭包；不让现有 timm 等掩盖漏包。"""
    import _winapi

    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    distributions = {canonicalize_name(d.metadata['Name']): d for d in metadata.distributions(path=[str(site)])}
    pending, selected, entries = ['torch', 'torchvision'], set(), set()
    while pending:
        name = canonicalize_name(pending.pop())
        if name in selected or name in overlay_packages:
            continue
        selected.add(name)
        dist = distributions[name]
        for item in dist.requires or []:
            requirement = Requirement(item)
            if requirement.marker is None or requirement.marker.evaluate({'extra': ''}):
                pending.append(requirement.name)
        for item in dist.files or []:
            source = Path(dist.locate_file(item)).resolve()
            if source.is_relative_to(site) and source.is_file():
                entries.add(source.relative_to(site).parts[0])
    target.mkdir()
    for name in sorted(entries):
        source, destination = site / name, target / name
        if source.is_dir():
            _winapi.CreateJunction(str(source), str(destination))
        else:
            os.link(source, destination)
    return sorted(selected)


def main(workspace: Path, source_image: Path, base_site: Path) -> None:
    from PIL import Image

    from app import image_background_runtime as runtime
    from scripts.installer.check_h3_release import BACKGROUND_FILES

    if workspace.exists():
        raise FileExistsError('请使用全新验收目录，防止已有缓存掩盖问题：' + str(workspace))
    workspace.mkdir(parents=True)
    for relative in BACKGROUND_FILES:
        target = workspace / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    manifest = runtime.load_dependency_manifest(workspace)
    base = workspace / 'base-site'
    base_packages = minimal_base(base_site, base, manifest['packages'])
    base_probe = subprocess.run(
        [sys.executable, '-S', '-c',
         ('import sys,importlib.util;sys.path.insert(0,sys.argv[1]);'
         'assert importlib.util.find_spec("timm") is None;'
         'assert importlib.util.find_spec("transformers") is None'), str(base)],
        capture_output=True, text=True, check=True,
    )
    assert not base_probe.stderr
    downloads = []
    original_download = runtime.download_verified

    def download(urls, *args, **kwargs):
        downloads.append(urls[0])
        return original_download(urls, *args, **kwargs)

    last_emit = [0.0]

    def emit(percent, message):
        if time.monotonic() - last_emit[0] > 3:
            print(message, flush=True)
            last_emit[0] = time.monotonic()

    with patch.object(runtime, 'download_verified', side_effect=download):
        dependencies = runtime.prepare_dependencies(workspace, emit)
        model = runtime.prepare_model(workspace, emit)
        initial_downloads = len(downloads)
        corrupt = dependencies / 'timm/__init__.py'
        data = corrupt.read_bytes()
        corrupt.write_bytes(bytes([data[0] ^ 1]) + data[1:])
        config = model / 'config.json'
        config.write_bytes(b'x' * config.stat().st_size)
        runtime.prepare_dependencies(workspace, emit)
        runtime.prepare_model(workspace, emit)
        assert corrupt.read_bytes() == data
        repaired_downloads = len(downloads) - initial_downloads
    with patch.object(runtime, 'download_verified', side_effect=AssertionError('完整资源不应触发下载')):
        runtime.prepare_dependencies(workspace)
        runtime.prepare_model(workspace)
    environment = {**os.environ, 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
                   'HF_HUB_CACHE': str(workspace / 'empty-hf'), 'PYTHONPATH': '', 'CUDA_VISIBLE_DEVICES': '',
                   'HF_MODULES_CACHE': str(workspace / 'hf-modules')}
    output = workspace / 'transparent.png'
    # -S 禁止加载系统/用户 site-packages；只添加新下载的依赖与配套 torch。
    bootstrap = ('import sys,runpy;sys.path[:0]=sys.argv[1:3];'
                 'worker=sys.argv[3];sys.argv=sys.argv[3:];runpy.run_path(worker,run_name="__main__")')
    result = subprocess.run(
        [sys.executable, '-S', '-c', bootstrap, str(dependencies), str(base),
         str(workspace / 'tools/image_background/worker.py'), '--model', str(model),
         '--input', str(source_image), '--output', str(output)],
        env=environment, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=600, check=False,
    )
    (workspace / 'worker.log').write_text(result.stdout + result.stderr, encoding='utf-8')
    if result.returncode:
        raise RuntimeError(result.stderr[-3000:])
    with Image.open(io.BytesIO(output.read_bytes())) as image:
        alpha = image.getchannel('A').getextrema()
        assert image.mode == 'RGBA' and alpha[0] < alpha[1]
        report = {'fresh_workspace': True, 'empty_hf_cache': True, 'base_packages': base_packages,
                  'initial_downloads': initial_downloads, 'repair_resources': repaired_downloads,
                  'reuse_without_download': True, 'dependency_version': manifest['version'],
                  'isolated_inference': True, 'mode': image.mode, 'size': image.size, 'alpha_extrema': alpha}
    assert initial_downloads == 5 and repaired_downloads == 2
    (workspace / 'result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--base-site', type=Path, default=ROOT / '.venv/Lib/site-packages')
    args = parser.parse_args()
    main(args.workspace.resolve(), args.input.resolve(), args.base_site.resolve())
