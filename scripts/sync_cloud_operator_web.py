"""将运营端唯一前端源同步进云服务 Docker 构建上下文。"""
from pathlib import Path
import hashlib
import json
import shutil

ROOT=Path(__file__).resolve().parents[1]
FILES=('index.html','style.css','main.js','user-tools.js','revenue.js','screen-layout.js','maintenance.js','operator-icon.png')


def main():
    source=ROOT/'cloud-operator/src'
    target=ROOT/'cloud_service/operator_web'
    target.mkdir(parents=True,exist_ok=True)
    hashes={}
    for name in FILES:
        shutil.copyfile(source/name,target/name)
        hashes[name]=hashlib.sha256((target/name).read_bytes()).hexdigest()
    (target/'manifest.json').write_text(json.dumps({'source':'cloud-operator/src','sha256':hashes},indent=2)+'\n',encoding='utf-8')
    print('Cloud operator Web assets synchronized')


if __name__=='__main__':main()
