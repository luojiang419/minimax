"""完整功能载荷快照与差异检查；排除凭据、任务、缓存及节点身份。"""
from __future__ import annotations

import argparse
import configparser
import hashlib
import io
import json
import os
from pathlib import Path

SOURCE_ROOTS = ('app', 'web', 'scripts', 'comfy_extensions', 'third_party', 'tools', 'desktop-workbench', 'node_monitor', 'vendor', 'gateway-runtime')
SKIP_DIRS = {'__pycache__', '.git', '.pytest_cache', '.ruff_cache', 'target', 'logs', 'outputs'}
DEPLOYMENT_FILES = {'models.json', 'llama-assets.json', 'cache-policy.json', 'gateway-supervisord.ini', 'server-updater.conf'}
OPENJUTSU_FILES = ('simple', 'advanced', 'advanced_maxq', 'people', 'object', 'mask', 'face', 'color', 'montage', 'fit')
OPENJUTSU_PICTURE_FILES = ('from_picture_solar_flux3', 'from_picture_motion_flux3', 'from_picture_describe_flux3', 'from_picture_prepare_flux3')


def required_payload():
    return {*(f'third_party/openjutsu/workflows/{name}.api.json' for name in OPENJUTSU_FILES),
            *(f'third_party/openjutsu/workflows/picture/{name}.api.json' for name in OPENJUTSU_PICTURE_FILES),
            'third_party/openjutsu/LICENSE', 'third_party/openjutsu/UPSTREAM.md',
            'app/cluster.py', 'app/cluster_management.py', 'app/cluster_config.py',
            'web/studio/cluster-settings.js', 'web/studio/cluster-settings.css',
            'scripts/audit_node_parity.py', 'scripts/prepare_cluster_image.py'}


def file_digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def supervisor_digest(path):
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(path.read_text(encoding='utf-8'))
    if config.has_section('program:minimax-comfy'):
        for key in ('autostart', 'autorestart'):
            config.set('program:minimax-comfy', key, '<hardware-profile>')
    stream = io.StringIO();config.write(stream)
    return hashlib.sha256(stream.getvalue().encode()).hexdigest()


def snapshot(root: Path):
    root = Path(root).resolve();files = {}
    for name in SOURCE_ROOTS:
        base = root / name
        if not base.is_dir() or base.is_symlink():
            continue
        for directory, dirs, entries in os.walk(base, followlinks=False):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (Path(directory)/d).is_symlink()]
            for entry in entries:
                path = Path(directory)/entry
                if path.suffix in {'.pyc', '.pyo', '.log', '.lock'}:
                    continue
                relative = path.relative_to(root).as_posix()
                if path.is_symlink():
                    files[relative] = {'link': os.readlink(path), 'exists': path.exists()}
                elif path.is_file():
                    files[relative] = {'sha256': file_digest(path), 'size': path.stat().st_size}
    deployment = root/'deployment'
    if deployment.is_dir():
        for path in deployment.iterdir():
            if path.is_file() and not path.is_symlink() and (path.suffix in {'.py','.cjs','.sh','.txt'} or path.name in DEPLOYMENT_FILES):
                files['deployment/'+path.name] = {'sha256': file_digest(path), 'size': path.stat().st_size}
        supervisor = deployment/'supervisord.ini'
        if supervisor.is_file():
            files['deployment/supervisord.ini'] = {'sha256': supervisor_digest(supervisor)}
    for name in ('requirements.txt','requirements-node.txt','requirements-image.txt','requirements-clone.txt','linux-version.json','linux-release.json','config/clone-settings.json'):
        path = root/name
        if path.is_file():
            files[name] = {'sha256': file_digest(path), 'size': path.stat().st_size}
    return {'schema':1, 'files':files, 'missing_required':sorted(name for name in required_payload() if name not in files)}


def compare(left, right):
    a,b=left['files'],right['files']
    return {'missing':sorted(set(a)-set(b)), 'extra':sorted(set(b)-set(a)),
            'changed':sorted(n for n in a.keys() & b.keys() if a[n]!=b[n])}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',default='/root/minimax-node')
    parser.add_argument('--output',required=True)
    parser.add_argument('--compare')
    args=parser.parse_args();data=snapshot(Path(args.root))
    Path(args.output).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    result={'files':len(data['files']),'missing_required':data['missing_required']}
    if args.compare:
        result['difference']=compare(json.loads(Path(args.compare).read_text(encoding='utf-8')),data)
    print(json.dumps(result,ensure_ascii=False))
    if data['missing_required'] or any(result.get('difference',{}).values()):raise SystemExit(1)


if __name__=='__main__':main()
