"""按项目缺项文件名/别名查找优云已挂载公共库，不下载或复制权重。"""
import json
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'outputs/youyun360'
catalog=json.loads((ROOT/'scripts/workflow-model-catalog.json').read_text(encoding='utf-8'))
resources={x['id']:x for x in catalog['resources']}
coverage=json.loads((OUT/'project-preset-coverage.json').read_text())
identifiers={ident for preset in coverage for ident in preset['missing_exact_resources']}
wanted={name.casefold() for ident in identifiers for name in [resources.get(ident,{}).get('filename'),
        *resources.get(ident,{}).get('aliases',[])] if name}
found={}
for base in ['/model/ModelScope','/model/HuggingFace']:
    for folder,dirs,names in os.walk(base):
        dirs[:]=[d for d in dirs if d not in ['.git','.cache','blobs','node_modules']]
        if len(Path(folder).relative_to(base).parts)>7:
            dirs[:]=[]
            continue
        for name in names:
            if name.casefold() in wanted:
                path=Path(folder)/name
                if path.is_file():found[str(path)]=path.stat().st_size
report={'wanted':sorted(wanted),'found':found,
        'method':'优云ModelScope/HuggingFace公共树，最多8层，精确basename及项目别名匹配。'}
(OUT/'latest-public-search.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'wanted_count':len(wanted),'found':found},ensure_ascii=False))
