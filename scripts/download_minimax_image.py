"""从魔搭下载本机16GB用权重；分块续传、SHA256校验，复用现有H3编码器。"""
import hashlib
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FILES = [
 ('diffusion_models/minimax_h3_image_pruned_w4a8.safetensors',12549794530,'517cc19b85348386f4df7c806dce80d839d0899e7cdaa3e1dbb09de964381dbb'),
 ('vae/minimax_h3_image_vae_fp16.safetensors',1168505312,'d80e9c2e5cfc9844869961ff5a58c9a9e52182df6bfb30b26018dd7f348721af')]

def download(relative,size,sha):
    target=ROOT/'vendor/ComfyUI/models'/relative
    if target.exists():
        with target.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
        if target.stat().st_size==size and digest==sha:return
        raise ValueError(f'已有文件校验失败，保留原文件：{target}')
    cache=ROOT/'vendor/clone-downloads/minimax-image'/sha
    cache.mkdir(parents=True,exist_ok=True);target.parent.mkdir(parents=True,exist_ok=True)
    url='https://modelscope.cn/models/Comfy-Org/MiniMax-H3-Image/resolve/master/'+relative
    chunk=512*1024*1024
    def part(i):
        start=i*chunk;end=min(size,start+chunk)-1;p=cache/f'{i:03}.part'
        if p.exists() and p.stat().st_size==end-start+1:return p
        req=urllib.request.Request(url,headers={'Range':f'bytes={start}-{end}'})
        with urllib.request.urlopen(req,timeout=120) as r:
            if r.status!=206 or not r.headers.get('Content-Range','').startswith(f'bytes {start}-{end}/'):raise ValueError('下载源未返回指定分块')
            with p.open('wb') as f:
                while b:=r.read(4*1024*1024):f.write(b)
        if p.stat().st_size!=end-start+1:raise ValueError('分块长度错误')
        print(f'{relative}: {i+1}/{(size+chunk-1)//chunk}',flush=True);return p
    with ThreadPoolExecutor(max_workers=6) as pool:parts=list(pool.map(part,range((size+chunk-1)//chunk)))
    tmp=target.with_suffix('.download');h=hashlib.sha256()
    with tmp.open('wb') as f:
        for p in parts:
            with p.open('rb') as source:
                while b:=source.read(8*1024*1024):f.write(b);h.update(b)
    if tmp.stat().st_size!=size or h.hexdigest()!=sha:raise ValueError('模型SHA256校验失败')
    tmp.replace(target)
    for p in parts:p.unlink()
    print(json.dumps({'file':relative,'sha256':sha}),flush=True)

def main():
    for entry in FILES:download(*entry)
if __name__=='__main__':main()
