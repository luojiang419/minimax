"""独立Linux节点的魔塔模型补齐；本地模型优先，下载与分卷校验后原子安装。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
from urllib.parse import urlsplit

from .clone_depth_runtime import check_canceled, download_verified, matches
from .process_lock import InterProcessLock


def modelscope_urls(spec):
    urls=[url for url in spec.get('urls', []) if urlsplit(url).scheme=='https'
          and urlsplit(url).netloc=='modelscope.cn' and urlsplit(url).path.startswith('/models/')]
    if not urls:
        raise ValueError('模型没有已核实的魔塔下载地址，请手动导入：'+spec.get('name',''))
    return urls


def target_path(model_root, relative):
    name=PurePosixPath(relative)
    if name.is_absolute() or '..' in name.parts or '\\' in relative or ':' in relative:
        raise ValueError('模型路径非法：'+relative)
    target=model_root/relative
    if not target.resolve().is_relative_to(model_root):
        raise ValueError('模型路径超出所选目录：'+relative)
    return target


def prepare_models(root, model_root, specs, required=None, emit=lambda *_:None, canceled=lambda:False):
    root,model_root=Path(root).resolve(),Path(model_root).resolve()
    required=sorted(set(specs if required is None else required))
    changed=False
    lock=InterProcessLock(root/'outputs/runtime/portable-models.lock',6*3600,lambda:check_canceled(canceled))
    with lock:
        for index,relative in enumerate(required):
            check_canceled(canceled)
            spec=specs[relative]
            if type(spec.get('size')) is not int or spec['size']<=0 or not re.fullmatch('[a-f0-9]{64}',spec.get('sha256','')):
                raise ValueError('模型完整性信息不完整：'+relative)
            target=target_path(model_root,relative)
            def progress(percent,message,index=index):
                emit(round((index*100+percent)/max(1,len(required))),message)
            if matches(target,spec,canceled,progress):
                continue
            target.parent.mkdir(parents=True,exist_ok=True)
            parts=spec.get('parts')
            temporary=target.with_name(target.name+'.assembling')
            cache=model_root/'.minimax-downloads'/hashlib.sha256(relative.encode()).hexdigest()[:24]
            if not temporary.resolve().is_relative_to(model_root) or not cache.resolve().is_relative_to(model_root):
                raise ValueError('模型下载缓存指向所选目录之外')
            if parts and temporary.is_file():temporary.unlink()
            needed=spec['size']
            if parts:
                for i,part in enumerate(parts):
                    saved=cache/f'{i:03d}.bin'
                    if not matches(saved,part,canceled):
                        partial=saved.with_name(saved.name+'.part')
                        needed+=max(0,part['size']-(partial.stat().st_size if partial.is_file() else 0))
            else:
                partial=target.with_name(target.name+'.part')
                if not partial.resolve().is_relative_to(model_root):raise ValueError('模型下载断点指向目录之外')
                needed=max(0,spec['size']-(partial.stat().st_size if partial.is_file() else 0))
            if shutil.disk_usage(target.parent).free<needed:
                raise RuntimeError('模型目录磁盘空间不足：'+str(target.parent))
            if parts:
                if sum(p['size'] for p in parts)!=spec['size']:
                    raise ValueError('模型分卷清单不完整：'+relative)
                downloaded=[]
                for i,part in enumerate(parts):
                    def part_progress(percent,message,i=i):
                        progress(round((i*100+percent)/len(parts)),message)
                    downloaded.append(download_verified(modelscope_urls(part),cache/f'{i:03d}.bin',part,part_progress,canceled))
                progress(100,'正在合并并校验模型分卷：'+target.name)
                digest=hashlib.sha256()
                with temporary.open('wb') as output:
                    for part in downloaded:
                        with part.open('rb') as source:
                            for block in iter(lambda:source.read(8*1024**2),b''):
                                check_canceled(canceled);output.write(block);digest.update(block)
                if temporary.stat().st_size!=spec['size'] or digest.hexdigest()!=spec['sha256']:
                    raise ValueError('模型分卷合并校验失败：'+relative)
                check_canceled(canceled)
                temporary.replace(target)
                for part in downloaded:part.unlink()
                if not any(cache.iterdir()):cache.rmdir()
            else:
                download_verified(modelscope_urls(spec),target,spec,progress,canceled)
            changed=True
        emit(100,'所需模型已就绪，已有本地模型不会重复下载')
    return changed


def qwen_specs(root, weights):
    manifest=json.loads((Path(root)/'scripts/qwen21-models.json').read_text(encoding='utf8'))['models']
    assets=json.loads((Path(root)/'deployment/models.json').read_text(encoding='utf8'))['assets'] if (Path(root)/'deployment/models.json').is_file() else {}
    result={}
    for category,filename in weights.items():
        relative=category+'/'+filename
        spec=manifest.get(relative) or assets.get('comfy/'+relative)
        if spec is None:
            raise ValueError('模型没有对应清单，请通过外部模型管理导入：'+filename)
        result[relative]=spec
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--model-dir',type=Path)
    parser.add_argument('--group',choices=['h3-text','h3-reference','h3-all','qwen','openjutsu','minimax-image'],required=True)
    parser.add_argument('--check-only',action='store_true')
    args=parser.parse_args()
    env_file=args.root/'deployment/node-env.json'
    env=json.loads(env_file.read_text()) if env_file.is_file() else {}
    models=args.model_dir or Path(env.get('MINIMAX_COMFY_DIR',str(args.root/'comfy')))/'models'
    filename={'qwen':'qwen21-models.json','openjutsu':'openjutsu-models.json','minimax-image':'minimax-image-models.json'}.get(args.group,'h3-models.json')
    specs=json.loads((args.root/'scripts'/filename).read_text(encoding='utf8'))['models']
    if args.group=='qwen':
        from .qwen_node_profile import model_for_gpu, detect_gpu, portable_weights
        selected=model_for_gpu(detect_gpu({**os.environ,**env}),model_root=models)
        specs=qwen_specs(args.root,portable_weights(selected))
    required=list(specs)
    if args.group in ['h3-text','h3-reference']:
        excluded='ref2va' if args.group=='h3-text' else 'fl2va'
        required=[name for name in specs if excluded not in name and not name.startswith('loras/')]
    if args.check_only:
        missing=[name for name in required if not matches(target_path(models.resolve(),name),specs[name])]
        print(json.dumps({'model_dir':str(models),'missing':missing},ensure_ascii=False))
        if missing:raise SystemExit(1)
        return
    prepare_models(args.root,models,specs,required,lambda percent,message:print(f'{percent}% {message}',flush=True))


if __name__=='__main__':main()
