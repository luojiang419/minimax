"""在优云部署目录绑定现有 ComfyUI 和共享权重，不下载模型。"""
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path('/root/minimax-workbench')
COMFY = Path('/root/ComfyUI')
sys.path.insert(0, str(ROOT))
from app.external_models import alias_path
MODELS = {
    'h3': ('H3', {
        'model': 'minimax/minimax_h3_fl2va_pruned_int8_convrot.safetensors',
        'ref_model': 'minimax/minimax_h3_ref2va_pruned_int8_convrot.safetensors',
        'clip': 'qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
        'vae': 'minimax_h3_video_vae_fp16.safetensors',
        'audio_vae': 'minimax_h3_audio_vae_fp32.safetensors',
        'turbo': 'Youyun360/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors'}),
    'qwen21': ('Qwen2.1', {'model': 'qwen/qwen_image_2.1_int8_convrot.safetensors',
        'clip': 'qwen3vl_8b_int8_convrot.safetensors', 'vae': 'qwen_image_2.1_vae_bf16.safetensors'}),
    'krea2': ('Krea2', {'model': 'krea2/krea2_turbo_int8_convrot.safetensors',
        'clip': 'qwen3vl_4b_bf16.safetensors', 'vae': 'qwen_image_vae.safetensors'}),
    'zimage': ('ZImage', {'model': 'Zimage/z_image_turbo_bf16.safetensors',
        'clip': 'qwen_3_4b.safetensors', 'vae': 'z_image_vae.safetensors'}),
}
CATEGORY = {'model': 'diffusion_models', 'ref_model': 'diffusion_models',
            'clip': 'text_encoders', 'vae': 'vae', 'audio_vae': 'vae', 'turbo': 'loras'}
FIELD = {'model': 'main', 'clip': 'encoder', 'vae': 'vae', 'audio_vae': 'audio'}
LABEL = {'clip': '文本编码器', 'vae': 'VAE', 'audio_vae': '音频 VAE', 'turbo': 'LoRA'}


def save(name, data):
    dest = ROOT / 'config' / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


resources, workflows, external = {}, [], {}
for family, (label, roles) in MODELS.items():
    components = {}
    for role, filename in roles.items():
        path = COMFY / 'models' / CATEGORY[role] / filename
        if not path.is_file():
            path = Path('/model/comfyui/models') / CATEGORY[role] / filename
        path = path.resolve(strict=True)
        components[role] = str(path)
        alias = alias_path(CATEGORY[role], str(path), ROOT)
        link = COMFY / 'models' / CATEGORY[role] / alias
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.is_symlink():
            link.symlink_to(path)
        key = f'youyun-{family}-{role}'
        resources[key] = dict(id=key, name=f'{label} {role}', family=label,
            category=LABEL.get(role, '视频主模型' if family == 'h3' else '图片主模型'),
            category_dir=CATEGORY[role], filename=path.name,
            path=str(path), bytes=path.stat().st_size, external=True)
    external[family] = dict(path='', components=components, loras=[], sources=[], default_roles=[])
    workflow = dict(id=f'youyun-{family}', name=f'优云 · {label}',
        type='视频' if family == 'h3' else '图片', family=label, supported=True,
        steps=20 if family in {'h3', 'qwen21'} else 9, cfg=1.0, loras=[])
    workflow.update({field: f'youyun-{family}-{role}' for role, field in FIELD.items() if role in roles})
    if family == 'h3':
        workflow['route'] = 'FL2VA'
    workflows.append(workflow)
save('external-models.json', dict(schema=1, models=external))
save('workflow-center.json', dict(schema=1, resources=resources, workflows=workflows,
    defaults={'图片': 'youyun-qwen21', '视频': 'youyun-h3'}, legacy_imported=True,
    settings=dict(directory='', network='auto', proxy='', auto_scan=True)))
save('workflow-policy.json', dict(ready_only=True))
save('assistant-settings.json', dict(enabled=False))
for category in set(CATEGORY.values()):
    os.utime(COMFY / 'models' / category, None)

for name in ('minimax_unbounded_scheduler', 'minimax_external_models', 'h3_generation_diagnostics'):
    shutil.copytree(ROOT / 'comfy_extensions' / name, COMFY / 'custom_nodes' / name, dirs_exist_ok=True)
startup = Path('/root/zealman-app/start-comfyui.sh')
backup = ROOT / 'deployment/backups/start-comfyui.sh'
backup.parent.mkdir(parents=True, exist_ok=True)
if not backup.exists():
    shutil.copy2(startup, backup)
text = startup.read_text()
line = 'export MINIMAX_PROJECT_ROOT="/root/minimax-workbench"\n'
if line not in text:
    text = text.replace('cd /root/ComfyUI', line + '\ncd /root/ComfyUI', 1)
    startup.write_text(text)
print(json.dumps(dict(resources=len(resources), workflows=len(workflows)), ensure_ascii=False))
