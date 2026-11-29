"""从标准累计发布构建 Qwen 2.1、H3 标准及 2× 超分基础离线安装包。"""
from __future__ import annotations

import argparse
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import build_offline_resources as b


def managed(payload, source, target, hashes):
    for name, sha in hashes.items():
        path = source / name
        payload.add(path, target + '/' + name, expected={'size': path.stat().st_size, 'sha256': sha})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resources', type=Path, required=True)
    parser.add_argument('--release', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--stage', type=Path, required=True)
    parser.add_argument('--webview', type=Path, required=True)
    parser.add_argument('--vc-redist', type=Path, required=True)
    parser.add_argument('--extra-model-root', type=Path, action='append', default=[])
    parser.add_argument('--application-revision', required=True)
    args = parser.parse_args()
    root, output, stage = args.resources.resolve(), args.output.resolve(), args.stage.resolve()
    release = args.release.resolve()
    source = b.ROOT
    application_commit = subprocess.check_output(['git', '-C', str(source), 'rev-parse', args.application_revision], text=True).strip()
    output.mkdir(parents=True, exist_ok=True)
    stage.mkdir(parents=True, exist_ok=True)
    receipt = b.read(release / 'h3-build-receipt.json')
    application = release / 'unpacked/{app}'
    assert receipt['complete_snapshot']
    assert b.digest(release / receipt['installer']['name']) == receipt['installer']['sha256']
    for name, sha in receipt['application_payload_sha256'].items():
        path = application / name
        if name == 'scripts/installer/THIRD_PARTY_NOTICES.md':
            path = application / 'THIRD_PARTY_NOTICES.md'
        elif name == 'scripts/installer/close-workbench.ps1':
            path = release / 'unpacked/{tmp}/close-workbench.ps1'
        assert b.digest(path) == sha, name
    for name, sha in b.read(application / 'web/studio/manifest.json').items():
        assert b.digest(application / 'web' / name) == sha, name
    for installer in (args.webview, args.vc_redist):
        subprocess.run(['powershell.exe', '-NoProfile', '-File', str(b.HERE / 'verify_microsoft_signature.ps1'),
                        '-Path', str(installer.resolve())], check=True)
    assert args.webview.stat().st_size > 30 * 1024**2

    sys.path.insert(0, str(source))
    models = {}
    for name in ('h3-models', 'qwen21-models'):
        for path, spec in b.read(source / f'scripts/{name}.json')['models'].items():
            models['vendor/ComfyUI/models/' + path] = spec
    upscale = b.read(source / 'scripts/clone-models.json')['models']['upscale/RealESRGAN_x2plus.pth']
    models['models/clone/upscale/RealESRGAN_x2plus.pth'] = upscale
    index = {}
    for library in [root / 'vendor/ComfyUI/models', *args.extra_model_root]:
        for directory, dirs, names in os.walk(library):
            dirs[:] = [d for d in dirs if d not in b.EXCLUDED]
            for name in names:
                path = Path(directory) / name
                index.setdefault((name, path.stat().st_size), []).append(path)
    payload = b.Payload()
    missing = []
    for name, spec in sorted(models.items()):
        local = root / name
        if not local.is_file() or local.stat().st_size != spec['size']:
            matches = index.get((Path(name).name, spec['size']), [])
            if not matches:
                missing.append(name)
                continue
            local = matches[0]
        payload.add(local.resolve(), name, model=True, expected=spec)
    if missing:
        b.write(stage / 'missing-models.json', {name: models[name] for name in missing})
        raise ValueError('缺少离线工作流模型：' + '\n'.join(missing))
    print(f'模型计划：{len(models)} 项，{sum(x["size"] for x in models.values()) / 2**30:.2f} GiB', flush=True)

    python = root / 'runtime/python/python.exe'
    dependency = b.read(source / 'scripts/h3-dependencies.json')
    environment = json.loads(subprocess.check_output([str(python), '-I', '-c',
        'import sys,json;sys.path.insert(0,sys.argv[1]);import torch;print(json.dumps(dict(version=list(sys.version_info[:2]),torch=torch.__version__,'
        'cuda=torch.version.cuda,arch=torch.cuda.get_arch_list())))',
        str(root / 'outputs/runtime/h3-python' / dependency['version'])], text=True).strip().splitlines()[-1])
    assert environment['version'] == [3, 12] and {'sm_75', 'sm_80', 'sm_86', 'sm_120'} <= set(environment['arch'])
    payload.tree(root / 'runtime/python', 'runtime/python', omitted=('Scripts',))
    payload.tree(root / 'runtime/ffmpeg', 'runtime/ffmpeg')

    payload.tree(root / 'vendor/ComfyUI', 'vendor/ComfyUI',
                 omitted=('custom_nodes', 'models', 'input', 'output', 'temp', 'user', 'tests', 'tests-unit', '.ci'))
    payload.files.pop('vendor/comfyui/extra_model_paths.yaml', None)
    dependency = b.read(source / 'scripts/h3-dependencies.json')
    image = b.read(source / 'scripts/minimax-image-dependencies.json')
    node_hashes = {name: sha for name, sha in dependency['nodes']['files'].items()
                   if not name.startswith('custom_nodes/minimax_fasth3_vsa/')}
    managed(payload, root / 'vendor/ComfyUI', 'vendor/ComfyUI', node_hashes)
    backend_hashes = {name[6:]: sha for name, sha in image['complete_backend_files'].items() if name.startswith('comfy/')}
    managed(payload, root / 'vendor/ComfyUI', 'vendor/ComfyUI', backend_hashes)
    for name, sha in image['archive']['files'].items():
        managed(payload, root / 'vendor/ComfyUI', 'vendor/ComfyUI', {name: sha})
    py_hashes = {name[7:]: sha for name, sha in dependency['backend']['files'].items() if name.startswith('python/')}
    overlay = 'outputs/runtime/h3-python/' + dependency['version']
    managed(payload, root / overlay, overlay, py_hashes)
    payload.generated(stage, overlay + '/ready.json', {'sha256': dependency['backend']['sha256']})
    payload.generated(stage, 'outputs/runtime/qwen-compat-active.json', {'version': dependency['version']})
    payload.tree(b.HERE / 'model-notices', 'outputs/offline-resources/licenses')
    # 大模型在 MediaWriter 写入分卷的同一轮读取中校验 SHA-256，避免先扫描再复制。
    runtime_payload = b.Payload()
    runtime_payload.files = {key: file for key, file in payload.files.items() if not file['model']}
    runtime_payload.verify(root / '.tmp/offline-resource-hash-cache.json')
    files = list(payload.files.values())
    b.write(stage / 'payload-sources.json', files)
    runtime = stage / 'runtime.zip'
    with zipfile.ZipFile(runtime, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
        for i, file in enumerate(f for f in files if not f['model']):
            archive.write(file['source'], file['path'])
            if i % 10000 == 0:
                print('压缩运行时文件：' + str(i), flush=True)
    application_zip = stage / 'application.zip'
    app_files = []
    application_sources = {}
    for name in receipt['application_payload_sha256']:
        if name == 'scripts/installer/close-workbench.ps1':
            continue
        relative = 'THIRD_PARTY_NOTICES.md' if name == 'scripts/installer/THIRD_PARTY_NOTICES.md' else name
        application_sources[relative] = application / relative
    application_sources['MiniMax-H3-Workbench.exe'] = application / 'MiniMax-H3-Workbench.exe'
    with zipfile.ZipFile(application_zip, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for name, path in sorted(application_sources.items()):
            archive.write(path, name)
            app_files.append(dict(path=name, size=path.stat().st_size, sha256=b.digest(path), model=False, application=True))
    manifest = dict(schema=4, version=receipt['app_version'], application_version=receipt['app_version'],
        source_commit=application_commit, profile='basic', environment=environment,
        dependency_version=dependency['version'], models=[], supplementalBytes=0,
        runtimeBytes=sum(f['size'] for f in files if not f['model']), applicationBytes=sum(f['size'] for f in app_files),
        files=[{k: v for k, v in f.items() if k != 'source'} for f in files], applicationFiles=app_files,
        vc_sha256=b.digest(args.vc_redist))
    writer = b.MediaWriter(output)
    try:
        manifest['runtimeArchive'] = writer.add(runtime, b.digest(runtime))
        for file in (f for f in files if f['model']):
            print('写入模型：' + file['path'], flush=True)
            model = writer.add(Path(file['source']), file['sha256'])
            model.update(path=file['path'], feature=b.feature_for(file['path']))
            manifest['models'].append(model)
        manifest['applicationArchive'] = writer.add(application_zip, b.digest(application_zip))
        manifest['webviewArchive'] = writer.add(args.webview.resolve(), b.digest(args.webview))
    finally:
        writer.close_volume()
    manifest['volumes'] = writer.volumes
    b.write(output / 'offline-manifest.json', manifest)
    embedded = stage / 'offline.json.gz'
    with gzip.open(embedded, 'wb', compresslevel=9) as stream:
        stream.write(json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode())
    exe = b.compile_native(output, embedded, args.vc_redist.resolve())
    harness_dir = stage / 'harness'
    harness_dir.mkdir(exist_ok=True)
    harness = b.compile_native(harness_dir, embedded, args.vc_redist.resolve(), preview=True)
    subprocess.run([str(harness), 'validate', '.', str(output / 'offline-manifest.json'), str(output)], check=True)
    delivery = [*writer.volumes, dict(name=exe.name, size=exe.stat().st_size, sha256=b.digest(exe))]
    result = dict(schema=1, built=True, full_install=True, application_version=receipt['app_version'],
        application_source_commit=application_commit, offline_builder_commit=subprocess.check_output(
            ['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip(),
        model_count=len(models), model_bytes=sum(x['size'] for x in models.values()), files=len(files),
        offline_presets=['qwen-default', 'h3-default', 'RealESRGAN_x2plus'],
        optional_resources='保留应用原有的按需选用和自动补齐入口，不预装额外模型或专用运行时。',
        excluded_models=['FastH3 VSA', 'VOSR 2.0', 'SeedVR2 3B'],
        manifest_sha256=b.digest(output / 'offline-manifest.json'), vc_redist_sha256=b.digest(args.vc_redist),
        application_receipt_sha256=b.digest(release / 'h3-build-receipt.json'), environment=environment, delivery=delivery,
        installer_sources={n: b.digest(b.HERE / n) for n in ('build_complete_offline.py', 'build_offline_resources.py',
            'verify_offline_resources.py', 'launcher/OfflineEngine.cs', 'launcher/OfflineProgram.cs',
            'launcher/FeatureDialog.cs', 'launcher/LauncherForm.cs')})
    b.write(output / 'offline-build-receipt.json', result)
    (output / 'SHA256SUMS.txt').write_text(''.join(f'{x["sha256"]}  {x["name"]}\n' for x in delivery), encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('delivery','installer_sources','offline_presets')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
