"""Linux独立通道发布：依赖及版本包匿名校验后，最后更新latest。"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.linux_updates import CHANNEL, UpdateEngine, validate_manifest
from scripts.build_linux_update import validate_dependencies
from scripts.publish_qwen21_models import remote_files

REPO='jiangjiang419/minimaxh3'
BASE=f'https://modelscope.cn/models/{REPO}/resolve/master/'


def verify(url,size,digest):
    result=hashlib.sha256();count=0
    with urllib.request.urlopen(urllib.request.Request(url,headers={'Cache-Control':'no-cache'}),timeout=90) as stream:
        while chunk:=stream.read(1024**2):
            count+=len(chunk);result.update(chunk)
            if count>size:raise ValueError('公开下载大小超过本地文件')
    if count!=size or result.hexdigest()!=digest:raise ValueError('魔塔匿名下载校验失败：'+url)
    return {'url':url,'size':count,'sha256':result.hexdigest(),'verified':True}


def upload(path,destination,known,immutable=True):
    local_hash=hashlib.sha256(path.read_bytes()).hexdigest()
    existing=known.get(destination)
    if existing:
        existing_hash=existing.get('Sha256') or existing.get('sha256')
        if immutable and existing_hash!=local_hash:raise ValueError('禁止覆盖已发布版本：'+destination)
    if not existing or not immutable:
        subprocess.run(['modelscope','upload',REPO,str(path),destination,'--repo-type','model',
                        '--commit-message','release: Linux '+destination,'--endpoint','https://modelscope.cn'],check=True)
    return verify(BASE+destination,path.stat().st_size,local_hash)


def dependencies(bundle: Path,verification: Path):
    manifest_path=ROOT/'scripts/h3-linux-dependencies.json'
    manifest=validate_dependencies(json.loads(manifest_path.read_text(encoding='utf-8')))
    known={item['Path']:item for item in remote_files(REPO)}
    results=[]
    for name in ['nodes','backend']:
        spec=manifest[name];filename=spec['urls'][0].rsplit('/',1)[1];path=bundle/filename
        if path.exists():
            if path.stat().st_size!=spec['size'] or hashlib.sha256(path.read_bytes()).hexdigest()!=spec['sha256']:raise ValueError('依赖构建包与清单不一致')
            results.append(upload(path,f"h3-deps/{manifest['version']}/{filename}",known))
        else:results.append(verify(spec['urls'][0],spec['size'],spec['sha256']))
    results.append(upload(manifest_path,f"h3-deps/{manifest['version']}/h3-linux-dependencies.json",known))
    verification.parent.mkdir(parents=True,exist_ok=True);verification.write_text(json.dumps(results,indent=2)+'\n')
    return results


def publish(output: Path,dependency_verification: Path | None=None):
    manifest=validate_manifest(json.loads((output/'latest.json').read_text(encoding='utf-8')))
    target=output/manifest['asset']['name']
    if target.stat().st_size!=manifest['asset']['size'] or hashlib.sha256(target.read_bytes()).hexdigest()!=manifest['asset']['sha256']:
        raise ValueError('Linux发布包与清单不一致')
    build_receipt=UpdateEngine(output/'verify-root').inspect_archive(target,manifest)
    if json.loads((output/'linux-build-receipt.json').read_text(encoding='utf-8'))!=build_receipt:raise ValueError('Linux构建凭据与包内快照不一致')
    with zipfile.ZipFile(target) as archive:
        for name in ['scripts/h3-dependencies.json','scripts/h3-linux-dependencies.json','app/linux_dependencies.py','app/h3_dependencies.py',
                     'app/server.py','app/comfy_client.py','app/linux_updates.py','scripts/shot-dependencies.json','web/shot-model-manifest.js','web/studio/shot-model-manifest.js']:
            if archive.read(name)!=(ROOT/name).read_bytes():raise ValueError('构建后启动文件或依赖清单已改变：'+name)
    dependency_manifest=json.loads((ROOT/'scripts/h3-linux-dependencies.json').read_text(encoding='utf-8'))
    if dependency_verification:
        receipt=json.loads(dependency_verification.read_text(encoding='utf-8'))
        manifest_path=ROOT/'scripts/h3-linux-dependencies.json'
        specs=[dependency_manifest[bundle] for bundle in ('nodes','backend')]+[
            {'urls':[BASE+f"h3-deps/{dependency_manifest['version']}/h3-linux-dependencies.json"],
             'size':manifest_path.stat().st_size,'sha256':hashlib.sha256(manifest_path.read_bytes()).hexdigest()}]
        for spec in specs:
            if not any(row.get('verified') and row['url']==spec['urls'][0] and row['sha256']==spec['sha256'] and row['size']==spec['size'] for row in receipt):
                raise ValueError('依赖公开校验凭据与本次清单不一致')
    else:dependencies(ROOT/'release/h3-deps'/dependency_manifest['version'],output/'dependency-verification.json')
    from scripts.shot_dependencies import load_manifest as load_shot_manifest,verify_remote as verify_shot_remote
    shot_verification=verify_shot_remote(load_shot_manifest(ROOT))
    (output/'shot-dependencies-verification.json').write_text(json.dumps(shot_verification,indent=2)+'\n',encoding='utf-8')
    known={item['Path']:item for item in remote_files(REPO)}
    results=[upload(target,f"updates/linux/releases/{manifest['version']}/{target.name}",known)]
    results.append(upload(output/'latest.json','updates/linux/latest.json',known,immutable=False))
    with urllib.request.urlopen(CHANNEL+'?t='+str(__import__('time').time_ns()),timeout=30) as response:remote=json.load(response)
    if remote!=manifest:raise ValueError('Linux latest清单回读不一致')
    (output/'public-verification.json').write_text(json.dumps(results,indent=2)+'\n')
    print(json.dumps({'published':True,'version':manifest['version'],'channel':CHANNEL}))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);parser.add_argument('--dependencies-only',action='store_true')
    parser.add_argument('--bundle',type=Path);parser.add_argument('--verification',type=Path)
    parser.add_argument('--dependency-verification',type=Path)
    args=parser.parse_args()
    if args.dependencies_only:dependencies(args.bundle,args.verification)
    else:publish(args.output,args.dependency_verification)
