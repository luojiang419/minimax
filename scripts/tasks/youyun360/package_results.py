"""保存可解码原作品、视频抽帧和组件引用凭据，供逐项视觉验收。"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'outputs/youyun360'
COMFY = Path('/root/ComfyUI')
ARTIFACTS = OUT / 'artifacts'
PREVIEWS = OUT / 'previews'
ARTIFACTS.mkdir(exist_ok=True)
PREVIEWS.mkdir(exist_ok=True)
suite = json.loads((OUT / 'suite.json').read_text())
components = {}
for name, check in suite.items():
    if check['status'] != 'generated': continue
    graph = json.loads((OUT / (name + '-prompt.json')).read_text())
    assets = []
    for n in graph.values():
        for field, category in [('unet_name', 'diffusion_models'), ('clip_name', 'text_encoders'),
                                 ('clip_name1', 'text_encoders'), ('clip_name2', 'text_encoders'),
                                 ('vae_name', 'vae'), ('ckpt_name', 'checkpoints'), ('lora_name', 'loras'),
                                 ('model_name', 'latent_upscale_models'), ('model', 'diffusion_models'), ('lora', 'loras')]:
            value = n['inputs'].get(field)
            if not isinstance(value, str) or value == 'pixel_space': continue
            if field == 'model_name':
                category = {'WanVideoVAELoader':'vae','WanVideoTextEncodeCached':'text_encoders'}.get(n['class_type'],category)
            if n['class_type'] == 'RIFE VFI' and field == 'ckpt_name':
                category = 'frame_interpolation'
                paths = [COMFY / 'custom_nodes/comfyui-frame-interpolation/ckpts/rife' / value]
            else:
                paths = [base / category / value for base in [COMFY / 'models', Path('/model/comfyui/models')]]
            path = next(p for p in paths if p.is_file())
            assets.append({'category': category, 'name': value, 'path': str(path),
                           'resolved': str(path.resolve()), 'bytes': path.stat().st_size})
    components[name] = assets
    for output in check['result']['outputs']:
        source = Path(output['path'])
        target = ARTIFACTS / source.name
        if not target.exists(): shutil.copy2(source, target)
        assert hashlib.sha256(target.read_bytes()).hexdigest() == output['sha256']
        if source.suffix == '.png':
            if (PREVIEWS / (name + '.jpg')).exists(): continue
            with Image.open(source) as im:
                im.load()
                ImageOps.contain(im.convert('RGB'), (768, 768)).save(PREVIEWS / (name + '.jpg'), quality=94)
        else:
            if (PREVIEWS / (name + '-temporal.jpg')).exists(): continue
            duration = float(output['ffprobe']['format']['duration'])
            frames = []
            for index, fraction in enumerate([0.04, 0.25, 0.5, 0.75, 0.95]):
                filename = PREVIEWS / f'{name}-frame{index}.jpg'
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(duration * fraction), '-i', str(source),
                    '-frames:v', '1', '-vf', 'scale=480:-1', str(filename)], check=True)
                frames.append(Image.open(filename).convert('RGB'))
            sheet = Image.new('RGB', (480 * len(frames), frames[0].height + 28), 'white')
            draw = ImageDraw.Draw(sheet)
            for index, frame in enumerate(frames):
                sheet.paste(frame, (480 * index, 28))
                draw.text((480 * index + 8, 7), f'{name} {duration * [0.04,0.25,0.5,0.75,0.95][index]:.2f}s', fill='black')
            sheet.save(PREVIEWS / (name + '-temporal.jpg'), quality=95)
(OUT / 'component-references.json').write_text(json.dumps(components, ensure_ascii=False, indent=2), encoding='utf-8')
images = [p for p in PREVIEWS.glob('*.jpg') if '-frame' not in p.name and '-temporal' not in p.name and not p.name.startswith('contact-')]
for batch in range(0, len(images), 8):
    sheet = Image.new('RGB', (4 * 384, 2 * 414), 'white')
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(images[batch:batch+8]):
        x, y = (index % 4) * 384, (index // 4) * 414
        with Image.open(path) as im: sheet.paste(ImageOps.contain(im, (384, 384)), (x, y + 28))
        draw.text((x + 7, y + 7), path.stem, fill='black')
    sheet.save(PREVIEWS / f'contact-{batch//8+1}.jpg', quality=95)
with tarfile.open(ROOT / 'outputs/youyun360-evidence.tar.gz', 'w:gz') as archive:
    archive.add(OUT, arcname='youyun360')
print(json.dumps({name: item['status'] for name, item in suite.items()}))
