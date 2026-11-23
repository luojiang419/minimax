"""镜头检测完整依赖清单及固定版本魔塔发布/匿名下载核验。"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REPO='jiangjiang419/minimaxh3'
FILENAMES={'model':'transnetv2.onnx','wasm':'ort-wasm-simd-threaded.wasm'}

def load_manifest(root=ROOT):
    manifest=json.loads((root/'scripts/shot-dependencies.json').read_text(encoding='utf-8'))
    if (manifest.get('schema')!=1 or manifest.get('feature')!='shot-detection' or manifest.get('repo')!=REPO
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}',manifest.get('version',''))
            or set(manifest.get('assets',{}))!=set(FILENAMES)):
        raise ValueError('镜头依赖必须包含完整模型与 WASM 快照')
    base=f'https://modelscope.cn/models/{REPO}/resolve/master/shot-deps/{manifest["version"]}/'
    for key,spec in manifest['assets'].items():
        if (spec.get('filename')!=FILENAMES[key] or type(spec.get('size')) is not int or spec['size']<=0
                or not re.fullmatch(r'[0-9a-f]{64}',spec.get('sha256','')) or spec.get('urls')!=[base+FILENAMES[key]]):
            raise ValueError('镜头依赖缺少有效大小/哈希或固定版本魔塔地址：'+key)
    return manifest

def client_manifest(manifest):
    return ('// 由 scripts/shot-dependencies.json 生成，勿手工编辑。\n'
            +'export const SHOT_DEPENDENCY_VERSION='+json.dumps(manifest['version'])+';\n'
            +'export const SHOT_ASSETS='+json.dumps(manifest['assets'],ensure_ascii=False,indent=2)+';\n').encode('utf-8')

def request(url):
    return urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'MiniMax-Shot-Dependency/1.0'}),timeout=90)

def remote_manifest(manifest):
    url=manifest['assets']['model']['urls'][0].rsplit('/',1)[0]+'/manifest.json'
    try:
        with request(url) as response:return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code==404:return None
        raise

def verify_asset(spec):
    digest=hashlib.sha256();size=0
    with request(spec['urls'][0]) as response:
        while block:=response.read(1024*1024):
            size+=len(block);digest.update(block)
            if size>spec['size']:raise ValueError('魔塔文件大小不符：'+spec['filename'])
    if size!=spec['size'] or digest.hexdigest()!=spec['sha256']:
        raise ValueError('魔塔文件大小或 SHA-256 不符：'+spec['filename'])
    return {'url':spec['urls'][0],'size':size,'sha256':digest.hexdigest(),'anonymous_full_download':True}

def verify_remote(manifest):
    if remote_manifest(manifest)!=manifest:raise ValueError('魔塔镜头依赖清单缺失或与当前构建不一致')
    return {'version':manifest['version'],'manifest_verified':True,'assets':{key:verify_asset(spec) for key,spec in manifest['assets'].items()}}

def publish(root,directory):
    manifest=load_manifest(root);remote=remote_manifest(manifest)
    if remote is not None:
        if remote!=manifest:raise ValueError('同版本魔塔镜头依赖已存在不同内容，禁止覆盖')
        return verify_remote(manifest)
    # 先核验全部本地文件，不能上传一半才发现另一份不可用。
    for spec in manifest['assets'].values():
        path=directory/spec['filename']
        if not path.is_file() or path.stat().st_size!=spec['size'] or hashlib.sha256(path.read_bytes()).hexdigest()!=spec['sha256']:
            raise ValueError('待上传镜头依赖缺失或哈希不符：'+str(path))
    from scripts.publish_qwen21_models import remote_files
    existing={row['Path']:row for row in remote_files(REPO)}
    prefix=f'shot-deps/{manifest["version"]}/'
    licenses={'TRANSNET-LICENSE':root/'desktop-workbench/src/clone-center/vendor/TRANSNET-LICENSE',
              'ORT-LICENSE':root/'desktop-workbench/src/clone-center/vendor/ort/LICENSE'}
    uploads=[(spec['filename'],directory/spec['filename']) for spec in manifest['assets'].values()]+list(licenses.items())
    # 公开同路径内容只能复用；部分发布中断时也不能覆盖不同资源。
    for filename,path in uploads:
        old=existing.get(prefix+filename)
        if old and (old.get('Size')!=path.stat().st_size or old.get('Sha256')!=hashlib.sha256(path.read_bytes()).hexdigest()):
            raise ValueError('魔塔已有不同内容，禁止覆盖：'+prefix+filename)
    for filename,path in uploads:
        if prefix+filename not in existing:
            subprocess.run(['modelscope','upload',REPO,str(path),prefix+filename,'--repo-type','model','--commit-message','deps: publish verified shot detection '+manifest['version'],'--endpoint','https://modelscope.cn'],check=True)
    # 所有大文件匿名全量下载通过后，最后上传该依赖版本清单。
    for spec in manifest['assets'].values():verify_asset(spec)
    subprocess.run(['modelscope','upload',REPO,str(root/'scripts/shot-dependencies.json'),prefix+'manifest.json','--repo-type','model','--commit-message','deps: publish complete shot manifest '+manifest['version'],'--endpoint','https://modelscope.cn'],check=True)
    return verify_remote(manifest)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--bundle',type=Path)
    parser.add_argument('--publish',action='store_true');parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();manifest=load_manifest(args.root)
    result=publish(args.root,args.bundle or args.root/'release/shot-deps'/manifest['version']) if args.publish else verify_remote(manifest)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=True))

if __name__=='__main__':
    import sys
    sys.path.insert(0,str(ROOT))
    main()
