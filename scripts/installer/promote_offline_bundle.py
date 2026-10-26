"""保留完整资源分卷，仅追加应用/兼容补丁层，提升为完整离线工作台。"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path

import build_offline_resources as b

PREFIXES = ('app', 'web', 'workflows', 'comfy_extensions', 'tools/clone_depth', 'tools/image_background',
            'third_party', 'scripts', 'desktop-workbench/src-tauri/prompts',
            'requirements.txt', 'requirements-clone.txt', 'THIRD_PARTY_NOTICES.md')


def promote(bundle: Path, revision: str, executable: Path, webview: Path, release: Path, vc_redist: Path | None = None):
    bundle = bundle.resolve()
    manifest = b.read(bundle / 'offline-manifest.json')
    previous = b.read(bundle / 'offline-build-receipt.json')
    if not previous.get('built') or b.digest(bundle / 'offline-manifest.json') != previous['manifest_sha256']:
        raise ValueError('原资源包缺少匹配的完整构建凭据')
    # Reuse references and build-time hashes; do not read/recompress 140 GiB of models.
    base_names = {p['name'] for asset in [manifest['runtimeArchive'], *manifest['models']] for p in asset['parts']}
    volumes = {v['name']: v for v in manifest['volumes']}
    for name in volumes:
        if b.relative_path(name) != name or '/' in name or Path(name).name != name or not name.endswith('.bin'):
            raise ValueError('原清单包含非法介质名称')
    for name in base_names:
        if (bundle / name).stat().st_size != volumes[name]['size']:
            raise ValueError('原资源分卷大小不符：' + name)
    commit = subprocess.check_output(['git', '-C', str(b.ROOT), 'rev-parse', '--verify', revision+'^{commit}'], text=True).strip()
    def git_file(path):
        return subprocess.check_output(['git', '-C', str(b.ROOT), 'show', commit+':'+path])
    version = json.loads(git_file('desktop-workbench/src-tauri/tauri.conf.json'))['version']
    release_receipt = b.read(release / 'h3-build-receipt.json')
    if release_receipt['app_version'] != version or not release_receipt.get('complete_snapshot'):
        raise ValueError('需要匹配版本的标准应用发布凭据')
    installer = release / release_receipt['installer']['name']
    if b.digest(installer) != release_receipt['installer']['sha256']:
        raise ValueError('标准应用安装包与发布凭据不符')
    bootstrap_bytes = {}
    for path, digest in release_receipt['bootstrap_sha256'].items():
        data = git_file(path)
        if hashlib.sha256(data).hexdigest() != digest:
            data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('应用源码与标准发布快照不符：'+path)
        bootstrap_bytes[path] = data
    actual = subprocess.check_output(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
        '& { param($p) [Diagnostics.FileVersionInfo]::GetVersionInfo($p).FileVersion }', str(executable.resolve())], text=True).strip()
    if actual.split('.')[:3] != version.split('.')[:3]:
        raise ValueError('工作台主程序版本不符：'+actual)
    if webview.stat().st_size < 30*1024**2:
        raise ValueError('WebView2 必须使用完整离线安装程序，不能使用在线 bootstrapper')
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
        str(b.HERE/'verify_microsoft_signature.ps1'), '-Path', str(webview.resolve())], check=True)
    stage = bundle / 'build' / ('complete-'+uuid.uuid4().hex[:8])
    source = stage / 'source'
    source.mkdir(parents=True)
    archive = subprocess.check_output(['git', '-C', str(b.ROOT), 'archive', '--format=zip', commit, *PREFIXES])
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        for entry in files.infolist():
            if entry.is_dir():
                continue
            relative = b.relative_path(entry.filename)
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(files.read(entry))
    shutil.copy2(executable, source/'MiniMax-H3-Workbench.exe')
    for relative, data in bootstrap_bytes.items():
        target = source/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    # Current full dependency manifests remain authoritative, even across skipped releases.
    dependency = b.read(source/'scripts/h3-dependencies.json')
    if dependency != b.read(source/'scripts/qwen21-dependencies.json'):
        raise ValueError('H3/Qwen 完整兼容快照不一致')
    for key, filename in (('nodes', 'h3-nodes.zip'), ('backend', 'h3-backend-win-py312.zip')):
        archive = b.find_archive(b.ROOT, dependency[key], [f'release/h3-deps/{dependency["version"]}/{filename}'])
        extracted = b.extract_verified(archive, dependency[key], stage/key)
        if key == 'nodes':
            shutil.copytree(extracted, source/'vendor/ComfyUI', dirs_exist_ok=True)
        else:
            shutil.copytree(extracted/'comfy', source/'vendor/ComfyUI', dirs_exist_ok=True)
            overlay = source/'outputs/runtime/h3-python'/dependency['version']
            shutil.copytree(extracted/'python', overlay, dirs_exist_ok=True)
            b.write(overlay/'ready.json', {'sha256': dependency[key]['sha256']})
    b.write(source/'outputs/runtime/qwen-compat-active.json', {'version': dependency['version']})
    # A new model requirement must be added explicitly, not silently omitted.
    base_models = {m['path']: m for m in manifest['models']}
    for path, expected in b.model_catalog(source).items():
        existing = base_models.get(path)
        if not existing or any(existing[k] != expected[k] for k in ('size', 'sha256')):
            raise ValueError('此应用要求新权重，需要先追加该模型分卷：'+path)
    base_files = {f['path']: f for f in manifest['files']}
    files = []
    application_zip = stage/'application.zip'
    with zipfile.ZipFile(application_zip, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zipped:
        for path in sorted(source.rglob('*')):
            if not path.is_file() or any(p in b.EXCLUDED for p in path.relative_to(source).parts):
                continue
            relative = b.relative_path(path.relative_to(source).as_posix())
            sha = b.digest(path)
            size = path.stat().st_size
            old = base_files.get(relative)
            if old and old['sha256'] == sha and old['size'] == size:
                continue
            if relative.startswith(('config/', 'outputs/web/', 'logs/')):
                raise ValueError('禁止将用户配置或作品作为应用快照：'+relative)
            zipped.write(path, relative)
            files.append(dict(path=relative, size=size, sha256=sha, model=False, application=True))
    prefix = f'MiniMax-H3-App-{version}-{uuid.uuid4().hex[:8]}'
    writer = b.MediaWriter(bundle, prefix=prefix)
    try:
        application_asset = writer.add(application_zip, b.digest(application_zip))
        webview_asset = writer.add(webview, b.digest(webview))
    finally:
        writer.close_volume()
    manifest.update(schema=4, version=version, application_version=version, application_source_commit=commit,
        applicationArchive=application_asset, applicationFiles=files, applicationBytes=sum(f['size'] for f in files),
        webviewArchive=webview_asset, dependency_version=dependency['version'],
        volumes=[v for v in manifest['volumes'] if v['name'] in base_names]+writer.volumes)
    embedded = stage/'offline.json.gz'
    with gzip.open(embedded, 'wb', compresslevel=9) as stream:
        stream.write(json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    temporary_output = stage/'compiled'
    temporary_output.mkdir()
    vc = stage/'vc_redist.x64.exe'
    # Preserve the already signed VC redistributable from the original build.
    original_vc = vc_redist or bundle/'build/vc_redist.x64.exe'
    if not original_vc.exists() or b.digest(original_vc) != previous['vc_redist_sha256']:
        raise ValueError('需要原构建的 VC++ 离线安装程序')
    shutil.copy2(original_vc, vc)
    exe = b.compile_native(temporary_output, embedded, vc)
    # Compile and validate before switching the public entry point and index.
    new_manifest = stage/'new-manifest.json'
    b.write(new_manifest, manifest)
    validator = b.compile_native(temporary_output, embedded, vc, preview=True)
    subprocess.run([str(validator), 'validate', '.', str(new_manifest)], check=True)
    shutil.copy2(bundle/'offline-build-receipt.json', stage/'previous-build-receipt.json')
    shutil.copy2(bundle/'offline-manifest.json', stage/'previous-manifest.json')
    shutil.copy2(exe, bundle/exe.name)
    shutil.copy2(new_manifest, bundle/'offline-manifest.json')
    receipt = dict(previous)
    receipt.update(application_version=version, application_source_commit=commit, full_install=True,
        manifest_sha256=b.digest(bundle/'offline-manifest.json'), reused_resource_volumes=len(base_names),
        resource_bytes_repacked=0, application_files=len(files), application_bytes=sum(f['size'] for f in files),
        application_exe_sha256=b.digest(executable), build_stage=str(stage),
        delivery=[*manifest['volumes'], dict(name=exe.name, size=exe.stat().st_size, sha256=b.digest(exe))])
    receipt['installer_sources'] = {name: b.digest(b.HERE/name) for name in (*previous['installer_sources'], 'promote_offline_bundle.py')}
    b.write(bundle/'offline-build-receipt.json', receipt)
    (bundle/'SHA256SUMS.txt').write_text('\n'.join(f'{x["sha256"]}  {x["name"]}' for x in receipt['delivery'])+'\n', encoding='utf-8')
    for name in set(volumes)-base_names-{v['name'] for v in writer.volumes}:
        old = bundle/name
        if name.startswith('MiniMax-H3-App-') and old.is_file() and not old.is_symlink():
            if not old.resolve().is_relative_to(bundle):
                raise ValueError('旧应用层路径超出分发目录')
            old.unlink()
    print(json.dumps(dict(bundle=str(bundle), application_version=version, reused_resource_volumes=len(base_names),
        repacked_model_bytes=0, addon_bytes=sum(x['size'] for x in writer.volumes), stage=str(stage)), ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--workbench-exe', type=Path, required=True)
    parser.add_argument('--webview-installer', type=Path, required=True)
    parser.add_argument('--application-release', type=Path, required=True)
    parser.add_argument('--vc-redist', type=Path)
    args = parser.parse_args()
    promote(args.bundle, args.revision, args.workbench_exe, args.webview_installer, args.application_release, args.vc_redist)


if __name__ == '__main__':
    main()
