"""逐项核对项目预设的指定资源；同家族其他版本不得冒充原预设通过。"""
import json
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'outputs/youyun360'
catalog=json.loads((ROOT/'scripts/workflow-model-catalog.json').read_text(encoding='utf-8'))
inventory=json.loads((OUT/'inventory.json').read_text())
files={}
for item in inventory['entries']:
    if item['exists']:files.setdefault(Path(item['name']).name.casefold(),[]).append(item['resolved'])
for base in ['/root/ComfyUI/models/loras','/model/comfyui/models/loras','/root/ComfyUI/models/upscale_models','/model/comfyui/models/upscale_models']:
    if not Path(base).is_dir():continue
    for folder,dirs,names in os.walk(base,followlinks=True):
        dirs[:]=[d for d in dirs if d not in ['.git','.cache']]
        for name in names:
            p=Path(folder)/name
            if p.is_file():files.setdefault(name.casefold(),[]).append(str(p.resolve()))
resources={x['id']:x for x in catalog['resources']}
rife=Path('/root/ComfyUI/custom_nodes/comfyui-frame-interpolation/ckpts/rife/rife49.pth')
if rife.is_file(): files.setdefault('rife49.pth',[]).append(str(rife.resolve()))
overrides={'qwen':'qwen_image_2.1_int8_convrot.safetensors','qwen-enc':'qwen3vl_8b_int8_convrot.safetensors',
           'qwen-vae':'qwen_image_2.1_vae_bf16.safetensors','z-vae':'z_image_vae.safetensors'}
for ident,filename in overrides.items():
    resources[ident]={**resources[ident],'filename':filename,'server_override':True}
for resource in resources.values():
    category=resource.get('category_dir')
    filename=resource.get('filename')
    if category and filename:
        for base in [Path('/root/ComfyUI/models'),Path('/model/comfyui/models')]:
            candidate=base/category/filename
            if candidate.is_file():files.setdefault(candidate.name.casefold(),[]).append(str(candidate.resolve()))
coverage=[]
for preset in catalog['presets']:
    identifiers=[preset.get(key) for key in ['main','base','encoder','vae','audio','style']]
    identifiers += [item['id'] for item in preset.get('loras',[]) if item.get('enabled',True)]
    identifiers += preset.get('dependencies',[])
    entries=[]
    for ident in filter(None,identifiers):
        resource=resources.get(ident,{})
        names=[resource.get('filename'),*resource.get('aliases',[])]
        found=list(dict.fromkeys(path for name in names if name for path in files.get(Path(name).name.casefold(),[])))
        entries.append({'id':ident,'filename':resource.get('filename'),'paths':found,
                        'server_override':resource.get('server_override',False),
                        'kind':resource.get('kind'),'category':resource.get('category')})
    missing=[item['id'] for item in entries if not item['paths'] and item.get('kind') not in ['workflow-runtime','moss-runtime']]
    coverage.append({'id':preset['id'],'family':preset['family'],'recipe':preset.get('recipe'),
                     'steps':preset.get('steps'),'components':entries,'missing_exact_resources':missing})
(OUT/'project-preset-coverage.json').write_text(json.dumps(coverage,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps([{k:v for k,v in p.items() if k in ['id','family','missing_exact_resources']} for p in coverage],ensure_ascii=False))
