"""将已在隔离解释器中验收的服务依赖冻结为完整魔塔快照。"""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path


def build(stage, output, manifest_path):
    version='20261120-service-python312-1'
    output.mkdir(parents=True,exist_ok=True)
    files={}
    with zipfile.ZipFile(output/'service-python.zip','w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for path in sorted(stage.rglob('*')):
            if not path.is_file() or '__pycache__' in path.parts or path.suffix in {'.pyc','.pyo'}:continue
            data=path.read_bytes();name=path.relative_to(stage).as_posix()
            files[name]={'size':len(data),'sha256':hashlib.sha256(data).hexdigest()};archive.writestr(name,data)
    data=(output/'service-python.zip').read_bytes()
    base=f'https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/h3-deps/{version}/'
    critical=['python.exe','python312.dll','python312.zip','python312._pth',
              'Lib/site-packages/fastapi/__init__.py','Lib/site-packages/uvicorn/__init__.py',
              'Lib/site-packages/psutil/_psutil_windows.pyd','Lib/site-packages/pydantic_core/_pydantic_core.cp312-win_amd64.pyd']
    spec={'schema':1,'feature':'service-python','version':version,'platform':'win_amd64','python':'3.12.10',
          'manifest_url':base+'manifest.json','archive':{'name':'service-python.zip','size':len(data),
          'sha256':hashlib.sha256(data).hexdigest(),'urls':[base+'service-python.zip']},'files':files,
          'critical_files':{name:files[name] for name in critical},
          'upstream_python':'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip',
          'role':'API/control only; ARM GPU inference uses independent native ARM64 runtime'}
    text=json.dumps(spec,ensure_ascii=False,indent=2)+'\n'
    manifest_path.write_text(text,encoding='utf-8');(output/'manifest.json').write_text(text,encoding='utf-8')
    print(json.dumps({'files':len(files),'archive_size':len(data),'sha256':spec['archive']['sha256']}))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--stage',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--manifest',type=Path,required=True)
    args=parser.parse_args();build(args.stage,args.output,args.manifest)
