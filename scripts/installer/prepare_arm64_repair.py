"""从已校验的官方环境及累计发布快照准备 ARM64 离线修复套件。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from app.arm64_runtime import digest, pe_machine


def prepare(reference, environment, output):
    offline = output / 'offline'
    official = json.loads((output / 'official-release.json').read_text(encoding='utf-8'))
    resources = []
    for asset in official['assets']:
        if 'beta-win-nvidia-arm64' not in asset['name']:
            continue
        path = offline / asset['name']
        expected = asset['digest'].removeprefix('sha256:')
        if path.stat().st_size != asset['size'] or digest(path) != expected:
            raise ValueError('官方环境分卷校验失败：' + path.name)
        resources.append({'name': path.name, 'size': path.stat().st_size, 'sha256': expected,
                          'url': asset['browser_download_url']})
    if len(resources) != 2:
        raise ValueError('需要完整的官方 ARM64 环境分卷')
    runtime = environment / 'standalone-env'
    if pe_machine(runtime / 'python.exe') != 0xaa64:
        raise ValueError('官方环境 Python 架构不匹配')
    wheel_resources = []
    # 在独立准备目录中展开原生 wheel；安装端执行完全相同的覆盖。
    for wheel in sorted((offline / 'wheels').glob('*.whl')):
        if not wheel.name.endswith('win_arm64.whl'):
            raise ValueError('拒绝非 ARM64 wheel')
        with zipfile.ZipFile(wheel) as source:
            if any('.data/' in name for name in source.namelist()):
                raise ValueError('wheel 包含未支持的 data 重定位')
            source.extractall(runtime / 'Lib/site-packages')
        package, version = ('comfy-kitchen', '0.2.40') if wheel.name.startswith('comfy_kitchen-') else ('comfy-aimdo', '0.6.0')
        with urllib.request.urlopen(f'https://pypi.org/pypi/{package}/{version}/json', timeout=30) as response:
            metadata = json.load(response)
        published = next(item for item in metadata['urls'] if item['filename'] == wheel.name)
        if digest(wheel) != published['digests']['sha256'] or wheel.stat().st_size != published['size']:
            raise ValueError('ARM64 wheel 与 PyPI 官方元数据不匹配')
        wheel_resources.append({'name': 'wheels/' + wheel.name, 'size': wheel.stat().st_size,
                                'sha256': digest(wheel), 'url': published['url']})
    if len(wheel_resources) != 2:
        raise ValueError('需要与 0.43.0 匹配的 comfy-kitchen 和 comfy-aimdo ARM64 wheels')
    source_manifest = json.loads((ROOT / 'scripts/h3-dependencies.json').read_text(encoding='utf-8'))
    backend = source_manifest['backend']
    archive = reference / 'outputs/runtime/h3-downloads' / source_manifest['version'] / 'backend.zip'
    if digest(archive) != backend['sha256']:
        raise ValueError('累计发布后端快照校验失败')
    support = output / '.support-source'
    support.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        for name, expected in backend['files'].items():
            if not name.startswith('comfy/'):
                continue
            data = source.read(name)
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(name)
            target = support / name.removeprefix('comfy/')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    for name, expected in source_manifest['nodes']['files'].items():
        if not name.startswith('custom_nodes/H3-Optimizations/'):
            continue
        source = reference / 'vendor/ComfyUI' / name
        if digest(source) != expected:
            raise ValueError('H3 节点不匹配累计来源：' + name)
        target = support / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    for name in ('minimax_unbounded_scheduler', 'minimax_canvas_loader', 'h3_generation_diagnostics', 'minimax_external_models'):
        shutil.copytree(ROOT / 'comfy_extensions' / name, support / 'custom_nodes' / name,
                        dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    from app.comfy_safety import install_input_safety
    install_input_safety(support)
    support_zip = offline / 'h3-arm64-support.zip'
    files = {}
    with zipfile.ZipFile(support_zip, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        for file in sorted(support.rglob('*')):
            if not file.is_file():
                continue
            name = file.relative_to(support).as_posix()
            if name.startswith('custom_nodes/H3-Optimizations/'):
                continue  # 此平台使用原生 SDPA，不激活尚未验收的优化及 x64 内核。
            if file.suffix.lower() in {'.dll', '.pyd', '.so', '.exe', '.cubin'}:
                continue  # H3-Optimizations 的可选 x64 内核不能进入 ARM64 支持包。
            files[name] = digest(file)
            target.write(file, name)
    # PyOpenGL 附带的旧 x86/x64 GLUT 与 H3 无关；从本次新解包的目录中移除。
    excluded = []
    for file in sorted(runtime.rglob('*')):
        if not file.is_file() or file.suffix.lower() not in {'.dll', '.pyd'}:
            continue
        machine = pe_machine(file)
        if machine in {0xaa64, 0xa641}:
            continue
        name = file.relative_to(runtime).as_posix()
        if name.startswith('Lib/site-packages/OpenGL/DLLS/'):
            excluded.append(name)
            continue
        # 此 Microsoft 签名 ARM64X CRT 在 PE 头中使用 AMD64 machine，包含 CHPE 元数据。
        if name == 'vcruntime140_1.dll':
            import pefile
            pe = pefile.PE(str(file))
            if not pe.DIRECTORY_ENTRY_LOAD_CONFIG.struct.CHPEMetadataPointer:
                raise ValueError('Microsoft CRT 不是 ARM64X')
            continue
        raise ValueError('发现非 ARM64 动态库：' + name)
    # 完整安装校验包含所有文件；启动只计算少量关键文件的哈希。
    inventory = {}
    for file in sorted(runtime.rglob('*')):
        if not file.is_file() or '__pycache__' in file.parts or file.suffix in {'.pyc', '.pyo'}:
            continue
        name = file.relative_to(runtime).as_posix()
        if name in excluded or name.startswith(('Lib/site-packages/comfy_kitchen-0.2.39.dist-info/',
                                               'Lib/site-packages/comfy_aimdo-0.5.6.dist-info/')):
            continue
        inventory['standalone-env/' + name] = {'size': file.stat().st_size, 'sha256': digest(file)}
    critical_names = ('standalone-env/python.exe', 'standalone-env/python313.dll',
                      'standalone-env/Lib/site-packages/torch/_C.cp313-win_arm64.pyd',
                      'standalone-env/Lib/site-packages/comfy_kitchen/backends/cuda/_C.abi3.pyd',
                      'standalone-env/Lib/site-packages/comfy_aimdo/aimdo.dll',
                      'standalone-env/Lib/site-packages/comfy_kitchen-0.2.40.dist-info/METADATA',
                      'standalone-env/Lib/site-packages/comfy_aimdo-0.6.0.dist-info/METADATA')
    manifest = {'schema': 1, 'version': '20261120-n1x-py313-cu134-1', 'platform': 'win_arm64',
                'python': '3.13.12', 'comfy_version': source_manifest['comfy_version'],
                'source_commit': '823c94434176acbe88dd4967e19b1be239d74d8f',
                'official_environment': json.loads((environment / 'manifest.json').read_text(encoding='utf-8')),
                'resources': resources, 'wheels': wheel_resources, 'excluded_files': excluded,
                'support': {'name': support_zip.name, 'size': support_zip.stat().st_size,
                            'sha256': digest(support_zip), 'files': files},
                'critical_files': {name: inventory[name] for name in critical_names},
                'runtime_files': inventory,
                'scope': 'H3 basic video with native SDPA; SageAttention/VSA/depth/upscale require separate device acceptance',
                'hardware_verified': False}
    path = ROOT / 'scripts/h3-arm64-dependencies.json'
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (output / path.name).write_bytes(path.read_bytes())
    print(json.dumps({'runtime_files': len(inventory), 'support_files': len(files),
                      'support_size': support_zip.stat().st_size, 'manifest_sha256': digest(path)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--environment', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.reference.resolve(), args.environment.resolve(), args.output.resolve())
