"""将已验证的 Linux 应用和完整依赖快照打包为新机部署包。"""
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
LAYOUT=ROOT/'deploy/linux-portable'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def build(application, dependencies, output):
    with zipfile.ZipFile(application) as archive:
        receipt=json.loads(archive.read('linux-release.json'))
        manifest=json.loads(archive.read('scripts/h3-linux-dependencies.json'))
        for name, expected in receipt['files'].items():
            if hashlib.sha256(archive.read(name)).hexdigest()!=expected:
                raise ValueError('应用资产哈希不匹配：'+name)
    installer=ast.parse((LAYOUT/'install.py').read_text(encoding='utf-8'))
    installer_version=next((node.value.value for node in installer.body if isinstance(node,ast.Assign)
        and any(isinstance(target,ast.Name) and target.id=='VERSION' for target in node.targets)
        and isinstance(node.value,ast.Constant)),None)
    if installer_version!=receipt['version']:raise ValueError('应用包版本与便携安装器不一致')
    node=dependencies/'nodes.zip'
    backend=dependencies/'backend.zip'
    for path,key in ((node,'nodes'),(backend,'backend')):
        if path.stat().st_size!=manifest[key]['size'] or digest(path)!=manifest[key]['sha256']:
            raise ValueError('依赖快照与应用清单不匹配：'+key)
    entries={
        'application.zip': application,
        'dependencies/nodes.zip':node, 'dependencies/backend.zip':backend,
        'install.sh':LAYOUT/'install.sh', 'install.py':LAYOUT/'install.py',
        'check.py':LAYOUT/'check.py', 'requirements-portable.txt':LAYOUT/'requirements-portable.txt',
        'README.md':LAYOUT/'README.md',
        'supervisord.ini':ROOT/'deploy/compute-node/runtime/supervisord.ini',
    }
    root_dir=f"MiniMax-H3-Linux-Portable-{receipt['version']}"
    files={}
    with tarfile.open(output,'x:gz',compresslevel=1) as target:
        for name,path in entries.items():
            # Windows 检出可能转换行尾，安装脚本和文档统一交付 LF。
            if path.suffix in {'.py','.sh','.md','.txt','.ini'}:
                data=path.read_bytes().replace(b'\r\n',b'\n')
                files[name]=hashlib.sha256(data).hexdigest()
                stream=io.BytesIO(data)
                info=tarfile.TarInfo(f'{root_dir}/{name}')
                info.size=len(data)
                info.mode=0o755 if name=='install.sh' else 0o644
                target.addfile(info,stream)
            else:
                info=tarfile.TarInfo(f'{root_dir}/{name}')
                info.size=path.stat().st_size
                files[name]=digest(path)
                with path.open('rb') as stream:
                    target.addfile(info,stream)
        data=(json.dumps({'schema':1,'version':receipt['version'],'commit':receipt['source_commit'],
                          'dependency_version':manifest['version'],'files':files},indent=2)+'\n').encode()
        info=tarfile.TarInfo(f'{root_dir}/bundle.json')
        info.size=len(data)
        target.addfile(info,io.BytesIO(data))
    print(json.dumps({'archive':str(output),'bytes':output.stat().st_size,'sha256':digest(output),
                      'application_files':len(receipt['files']),'dependency_version':manifest['version']}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--application',required=True,type=Path)
    p.add_argument('--dependencies',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    args=p.parse_args()
    build(args.application,args.dependencies,args.output)
