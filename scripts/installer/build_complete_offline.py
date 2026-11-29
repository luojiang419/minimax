"""从标准应用发布和当前完整依赖快照重建全新离线分卷。"""
from __future__ import annotations

import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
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
    parser.add_argument('--dlss5', type=Path, required=True)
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
    from app.workflow_center import Center, references
    from app import local_assistant_models as assistant
    catalog = Center(source).catalog()
    resources = {x['id']: x for x in catalog['resources']}
    presets = [x for x in catalog['presets'] if x.get('supported')]
    required = {id for preset in presets for id in references(preset)}
    # 所有内置工作流默认配置，以及标准视频/克隆、旧完整包保留的基础资源。
    models = b.model_catalog(source)
    models = {name: spec for name, spec in models.items()
              if 'fastvideo_vsa' not in name and '/VOSR2/' not in name}
    for name, spec in b.read(source / 'scripts/minimax-image-models.json')['models'].items():
        models['vendor/ComfyUI/models/' + name] = spec
    for id in sorted(required):
        spec = resources[id]
        if spec.get('kind') in {'workflow-runtime', 'moss-runtime', 'bundled-wildcards'} or spec.get('bundled'):
            continue
        prefix = 'vendor/ComfyUI/models/' + spec['category_dir'] + '/' + spec['filename']
        if spec.get('kind') == 'directory':
            for name, item in spec['files'].items():
                models[prefix + '/' + name] = item
        else:
            models[prefix] = {**spec, 'size': spec['bytes']}
    for id in ('qwen35-9b-q4', 'qwen35-9b-mmproj', 'qwen35-9b-heretic', 'qwen35-9b-heretic-mmproj'):
        spec = assistant.ASSETS[id]
        models['data/assistant-models/' + spec['filename']] = spec
    sam = b.read(source / 'scripts/creative-tools-resources.json')['resources']['sam']
    sam_source = root / 'models/atlas/sam-vit-base' / sam['version']
    for name, sha in sam['files'].items():
        models[f'models/atlas/sam-vit-base/{sam["version"]}/{name}'] = {
            'sha256': sha, 'size': (sam_source / name).stat().st_size}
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
    payload.tree(root / 'runtime/dlss', 'runtime/dlss', omitted=('cache',))
    dlss = b.read(source / 'scripts/dlss5-runtime.json')
    for name, spec in dlss['files'].items():
        local = args.dlss5.resolve() / name
        payload.add(local, 'runtime/dlss5-v3.0/' + name, expected=spec)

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
    for name, target in [('workflow', 'outputs/runtime/workflow-extensions'), ('moss', 'outputs/runtime/moss-runtime'),
                         ('qwen21-background', 'outputs/runtime/image-background-python')]:
        data = b.read(source / f'scripts/{name}-dependencies.json')
        destination = target + '/' + data['version']
        hashes = data['archive']['files']
        if name == 'qwen21-background':
            hashes = {p[7:]: sha for p, sha in hashes.items() if p.startswith('python/')}
        managed(payload, root / destination, destination, hashes)
    clone = b.read(source / 'scripts/clone-models.json')
    for key, target in [('quality_python_dependencies', 'outputs/runtime/clone-quality-pydeps'),
                        ('tracking_python_source', 'outputs/runtime/clone-tracking-python')]:
        spec = clone[key]
        destination = target + '/' + spec['version']
        payload.tree(root / destination, destination)
    payload.tree(root / 'vendor/clone-llama', 'vendor/clone-llama')
    payload.tree(root / 'data/assistant-models/gpu-runtime', 'data/assistant-models/gpu-runtime')
    for name in ('tools/clone_depth', 'tools/image_background', 'third_party/video-depth-anything',
                 'third_party/h3-fun-control', 'third_party/qwen-image21'):
        payload.tree(root / name, name)
    payload.tree(b.HERE / 'model-notices', 'outputs/offline-resources/licenses')
    payload.verify(root / '.tmp/offline-resource-hash-cache.json')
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
    with zipfile.ZipFile(application_zip, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for path in sorted(application.rglob('*')):
            if not path.is_file() or any(p in b.EXCLUDED for p in path.relative_to(application).parts):
                continue
            name = path.relative_to(application).as_posix()
            archive.write(path, name)
            app_files.append(dict(path=name, size=path.stat().st_size, sha256=b.digest(path), model=False, application=True))
    manifest = dict(schema=4, version=receipt['app_version'], application_version=receipt['app_version'],
        source_commit=application_commit, profile='complete', environment=environment,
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
        offline_presets=[dict(id=p['id'], name=p['name']) for p in presets],
        excluded_models=['FastH3 VSA', 'VOSR 2.0', 'SeedVR2 3B'],
        manifest_sha256=b.digest(output / 'offline-manifest.json'), vc_redist_sha256=b.digest(args.vc_redist),
        application_receipt_sha256=b.digest(release / 'h3-build-receipt.json'), environment=environment, delivery=delivery,
        installer_sources={n: b.digest(b.HERE / n) for n in ('build_complete_offline.py', 'build_offline_resources.py',
            'verify_offline_resources.py', 'launcher/OfflineEngine.cs', 'launcher/OfflineProgram.cs')})
    b.write(output / 'offline-build-receipt.json', result)
    (output / 'SHA256SUMS.txt').write_text(''.join(f'{x["sha256"]}  {x["name"]}\n' for x in delivery), encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('delivery','installer_sources','offline_presets')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
