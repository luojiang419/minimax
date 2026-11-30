"""核对官方魔搭模型SHA元数据及匿名下载可达性。"""
import json,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def verify(root=ROOT):
    data=json.loads((Path(root)/'scripts/minimax-image-models.json').read_text(encoding='utf-8'));result=[]
    repo='Comfy-Org/MiniMax-H3-Image'
    listing=json.load(urllib.request.urlopen(f'https://modelscope.cn/api/v1/models/{repo}/repo/files?Recursive=true',timeout=60))
    entries={x['Path']:x for x in listing['Data']['Files']}
    for name,spec in data['models'].items():
        entry=entries[name]
        if entry['Size']!=spec['size'] or entry['Sha256']!=spec['sha256']:raise ValueError('官方模型元数据与固定清单不符：'+name)
        req=urllib.request.Request(spec['urls'][0],headers={'Range':'bytes=0-63'})
        with urllib.request.urlopen(req,timeout=60) as response:
            if response.status not in (200,206) or len(response.read(64))!=64:raise ValueError('模型匿名下载失败')
        result.append({'model':name,'metadata_sha256_verified':True,'anonymous_range_verified':True})
    return result
if __name__=='__main__':print(json.dumps(verify(),ensure_ascii=False))
