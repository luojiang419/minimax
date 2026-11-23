"""由 build_h3_dependencies.py --moss 调用，构建已验证的 MOSS 完整独立兼容快照。"""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path


def build(output, manifest, version, repo, backend, packages, additional, nodes, base_version='20261025-turing-1'):
    output = Path(output)
    if output.exists():
        raise FileExistsError('禁止复用 MOSS 依赖暂存目录，请使用新版本或新输出目录')
    files = {}
    blocked = {'.safetensors', '.gguf', '.pth', '.pt', '.ckpt', '.zip', '.whl', '.pyc'}

    def collect(directory, prefix, *, skip_overridden=False):
        directory = Path(directory)
        if not directory.is_dir():
            raise ValueError('依赖目录缺失：'+str(directory))
        for path in directory.rglob('*'):
            if not path.is_file():
                continue
            relative = path.relative_to(directory)
            if any(part in {'__pycache__', '.git', 'node_modules', '.pytest_cache', '.env'} for part in relative.parts) or path.suffix.lower() in blocked:
                continue
            first = relative.parts[0]
            if skip_overridden and ((Path(packages)/first).exists() or first.startswith('diffusers-')):
                continue
            if first == 'diffusers-0.42.1.dist-info':
                continue  # 已验证应使用 0.35.2；不能把失败试验的元数据带进快照。
            if prefix == 'python_packages' and first in {'torch', 'torchvision'}:
                raise ValueError('MOSS 补充包不得替换 PyTorch / torchvision')
            files[(Path(prefix)/relative).as_posix()] = path

    collect(backend, 'backend')
    for path in additional or []:
        collect(path, 'python_packages', skip_overridden=True)
    collect(packages, 'python_packages')
    for path in nodes or []:
        collect(path, 'custom_nodes/'+Path(path).name)
    output.mkdir(parents=True)
    archive = output/'moss-runtime-win-py312.zip'
    hashes = {}
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for index, (name, path) in enumerate(sorted(files.items())):
            raw = path.read_bytes()
            hashes[name] = hashlib.sha256(raw).hexdigest()
            bundle.writestr(name, raw)
            if index % 1000 == 0:
                print(f'MOSS snapshot {index}/{len(files)}', flush=True)
    digest = hashlib.sha256()
    with archive.open('rb') as source:
        for block in iter(lambda: source.read(8*1024*1024), b''):
            digest.update(block)
    data = {'schema': 1, 'feature': 'moss', 'version': version, 'python': '3.12', 'platform': 'win_amd64',
            'base_dependency_version': base_version, 'base_packages': ['torch', 'torchvision'],
            'backend_commit': '6d352802d8f8b9133f664a1757d6c6d26390c335',
            'packages': {'diffusers': '0.35.2', 'comfy-kitchen': '0.2.40', 'comfy-aimdo': '0.6.0', 'comfyui-frontend-package': '1.57.6'},
            'archive': {'name': archive.name, 'size': archive.stat().st_size, 'sha256': digest.hexdigest(), 'files': hashes,
                        'urls': [f'https://modelscope.cn/models/{repo}/resolve/master/h3-deps/{version}/{archive.name}']}}
    Path(manifest).write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    (output/'moss-dependencies.json').write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(f'MOSS complete snapshot {len(hashes)} files, {archive.stat().st_size} bytes', flush=True)
