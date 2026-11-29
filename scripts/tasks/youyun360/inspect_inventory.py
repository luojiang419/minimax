"""核对 ComfyUI 注册条目的真实文件，不把失效链接计为可用模型。"""
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'outputs/youyun360'
OUT.mkdir(parents=True, exist_ok=True)
info = json.load(urllib.request.urlopen('http://127.0.0.1:6006/object_info'))
(OUT / 'object_info.json').write_text(json.dumps(info, ensure_ascii=False), encoding='utf-8')
categories = {'UNETLoader': ('diffusion_models', 'unet_name'), 'CLIPLoader': ('text_encoders', 'clip_name'),
              'VAELoader': ('vae', 'vae_name'), 'CheckpointLoaderSimple': ('checkpoints', 'ckpt_name')}
inventory = []
for loader, (category, field) in categories.items():
    for name in info[loader]['input']['required'][field][0]:
        matches = [base / category / name for base in [Path('/root/ComfyUI/models'), Path('/model/comfyui/models')]]
        path = next((p for p in matches if p.is_file()), None)
        inventory.append({'loader': loader, 'name': name, 'exists': bool(path),
                          'path': str(path) if path else '', 'resolved': str(path.resolve()) if path else '',
                          'bytes': path.stat().st_size if path else None,
                          'virtual': category == 'vae' and name == 'pixel_space'})
report = {'entries': inventory, 'count': len(inventory),
          'unique_files': len({x['resolved'] for x in inventory if x['exists']}),
          'broken_references': [x['name'] for x in inventory if not x['exists'] and not x['virtual']]}
(OUT / 'inventory.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({k: v for k, v in report.items() if k != 'entries'}, ensure_ascii=False))
