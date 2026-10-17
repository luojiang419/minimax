"""透明 PNG 的独立 BiRefNet CPU 后处理，不依赖旧 Qwen 项目。"""
from __future__ import annotations

import io
import json
import os
import shutil
from functools import lru_cache
from pathlib import Path

from PIL import Image

from .clone_depth_runtime import download_verified, matches
from .config import ROOT_DIR
from .process_lock import InterProcessLock


def model_directory() -> Path:
    return ROOT_DIR / 'models/image-background/BiRefNet'


def prepare_model(emit=lambda *_: None) -> Path:
    manifest = json.loads((ROOT_DIR / 'scripts/qwen21-background-model.json').read_text(encoding='utf-8'))
    target = model_directory()
    cache = Path(os.environ.get('HF_HUB_CACHE', Path.home() / '.cache/huggingface/hub'))
    snapshot = cache / 'models--ZhengPeng7--BiRefNet/snapshots' / manifest['revision']
    with InterProcessLock(ROOT_DIR / 'outputs/runtime/image-background-model.lock', 1800):
        for name, spec in manifest['files'].items():
            if name not in {'config.json', 'BiRefNet_config.py', 'birefnet.py', 'model.safetensors'}:
                raise RuntimeError('透明背景模型清单包含未知文件')
            destination = target / name
            if matches(destination, spec):
                continue
            cached = snapshot / name
            if matches(cached, spec):
                emit(0, f'正在补齐透明背景模型：{name}')
                destination.parent.mkdir(parents=True, exist_ok=True)
                temporary = destination.with_suffix(destination.suffix + '.tmp')
                shutil.copyfile(cached, temporary)
                temporary.replace(destination)
            else:
                download_verified(spec['urls'], destination, spec, emit)
    return target


@lru_cache(maxsize=1)
def _model():
    import torch
    from transformers import AutoModelForImageSegmentation

    path = prepare_model()
    try:
        model = AutoModelForImageSegmentation.from_pretrained(str(path), trust_remote_code=True, local_files_only=True)
    except ImportError as exc:
        raise RuntimeError('透明背景运行依赖不完整，请安装 requirements-image.txt') from exc
    torch.set_num_threads(min(8, max(1, torch.get_num_threads())))
    return model.eval().to('cpu').float()


def make_transparent(raw: bytes) -> bytes:
    import torch
    from torchvision import transforms

    with Image.open(io.BytesIO(raw)) as source:
        image = source.convert('RGBA')
    transform = transforms.Compose([transforms.Resize((1024, 1024)), transforms.ToTensor(),
                                    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])
    with torch.inference_mode():
        prediction = _model()(transform(image.convert('RGB')).unsqueeze(0))[-1].sigmoid()[0, 0].cpu()
    image.putalpha(transforms.ToPILImage()(prediction).resize(image.size, Image.Resampling.LANCZOS))
    output = io.BytesIO()
    image.save(output, format='PNG')
    return output.getvalue()
