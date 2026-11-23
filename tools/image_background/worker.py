"""仅在独立 CPU 进程中加载透明背景依赖，禁止在线查找模型。"""
from __future__ import annotations

import argparse
from pathlib import Path


def main(model_path: Path, source: Path, target: Path) -> None:
    import torch
    from PIL import Image
    from torchvision import transforms
    from transformers import AutoModelForImageSegmentation

    torch.set_num_threads(min(8, max(1, torch.get_num_threads())))
    model = AutoModelForImageSegmentation.from_pretrained(
        str(model_path), trust_remote_code=True, local_files_only=True,
    ).eval().to('cpu').float()
    with Image.open(source) as original:
        image = original.convert('RGBA')
    transform = transforms.Compose([
        transforms.Resize((1024, 1024)), transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    with torch.inference_mode():
        prediction = model(transform(image.convert('RGB')).unsqueeze(0))[-1].sigmoid()[0, 0].cpu()
    image.putalpha(transforms.ToPILImage()(prediction).resize(image.size, Image.Resampling.LANCZOS))
    image.save(target, format='PNG')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    main(args.model, args.input, args.output)
