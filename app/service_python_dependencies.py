"""独立服务解释器的完整下载合同，不依赖第三方模块。"""
import json
import re
from pathlib import Path


def load(root):
    data=json.loads((Path(root)/'scripts/service-python.json').read_text(encoding='utf-8'))
    validate(data)
    return data


def validate(data):
    if (data.get('schema')!=1 or data.get('feature')!='service-python' or data.get('platform')!='win_amd64'
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}',data.get('version',''))):
        raise ValueError('服务Python完整清单无效')
    base=f'https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/h3-deps/{data["version"]}/'
    spec=data['archive']
    if (spec.get('urls')!=[base+'service-python.zip'] or data.get('manifest_url')!=base+'manifest.json'
            or spec.get('size',0)<=0 or not re.fullmatch(r'[a-f0-9]{64}',spec.get('sha256',''))):
        raise ValueError('服务Python下载未固定到完整版本')
    required={'python.exe','python312.dll','python312.zip','python312._pth','Lib/site-packages/fastapi/__init__.py',
              'Lib/site-packages/uvicorn/__init__.py','Lib/site-packages/psutil/_psutil_windows.pyd'}
    if not required<=data.get('files',{}).keys() or not required<=data.get('critical_files',{}).keys():
        raise ValueError('服务Python缺少完整解释器或关键模块')
    for name,spec in data['files'].items():
        if (name.startswith('/') or ':' in name or '\\' in name or '..' in name.split('/')
                or type(spec.get('size')) is not int or spec['size']<0 or not re.fullmatch(r'[a-f0-9]{64}',spec.get('sha256',''))):
            raise ValueError('服务Python文件快照非法')
    return data
