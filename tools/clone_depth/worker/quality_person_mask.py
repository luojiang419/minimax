"""BiRefNet 人物遮罩；与视频深度模型档位独立。"""

from __future__ import annotations

import hashlib
import os
import sys
import types
from pathlib import Path
from typing import Callable

import numpy as np


TRUSTED_FILES = {
    "BiRefNet_config.py": "e7b8c2a74f6cea6a59553d517f71d47f2c1d90e670a13416af17c25fe2f3dc52",
    "birefnet.py": "208771ae626f653d64128fbf2d6ac9f8e645c5cc5e286258a73ec3322bbfe5ef",
    "config.json": "c97ea21569daf66b205491a4635147dd3bc42c7c168b89d7d75b53f67ef548ae",
}
MODEL_NAME = "BiRefNet"
INPUT_SIZE = 1024


def validate_model_code(model_path: Path) -> None:
    for name, expected in TRUSTED_FILES.items():
        file = model_path / name
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"BiRefNet 模型文件缺失或校验失败：{name}")


def install_inference_compat() -> None:
    """BiRefNet 只需要训练期 Kornia 符号，推理时不执行它。"""
    if "kornia.filters" in sys.modules:
        return
    package = types.ModuleType("kornia")
    package.__path__ = []
    filters = types.ModuleType("kornia.filters")

    def training_only_laplacian(*_args, **_kwargs):
        raise RuntimeError("BiRefNet 推理不支持训练期 Laplacian 分支")

    filters.laplacian = training_only_laplacian
    package.filters = filters
    sys.modules["kornia"] = package
    sys.modules["kornia.filters"] = filters


def extract_quality_masks(frames: np.ndarray, progress: Callable[[int, str], None]) -> np.ndarray:
    import cv2
    import torch
    from PIL import Image
    from torchvision.transforms import Compose, Normalize, Resize, ToTensor
    from transformers import AutoModelForImageSegmentation

    if not torch.cuda.is_available():
        raise RuntimeError("quality 人物分割需要 NVIDIA CUDA GPU")
    model_root = Path(os.getenv("SHIYIN_VIDEO_DEPTH_MODEL_ROOT") or Path(__file__).resolve().parents[1] / "runtime/models")
    model_path = model_root / "person-mask/quality-birefnet"
    validate_model_code(model_path)
    if not (model_path / "model.safetensors").is_file():
        raise FileNotFoundError("BiRefNet 权重尚未安装，请重新开始任务以完成下载")
    install_inference_compat()
    model = AutoModelForImageSegmentation.from_pretrained(
        model_path, local_files_only=True, trust_remote_code=True, dtype=torch.float16,
    ).to("cuda").eval()
    transform = Compose([
        Resize((INPUT_SIZE, INPUT_SIZE)), ToTensor(),
        Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    masks = []
    detected = 0
    try:
        for index, frame in enumerate(frames):
            tensor = transform(Image.fromarray(frame)).unsqueeze(0).to(device="cuda", dtype=torch.float16)
            with torch.inference_mode(), torch.autocast(device_type="cuda", dtype=torch.float16):
                logits = model(tensor)[-1]
            probability = torch.sigmoid(logits)[0, 0].float().cpu().numpy()
            probability = np.clip(cv2.resize(
                probability, (frame.shape[1], frame.shape[0]), interpolation=cv2.INTER_CUBIC,
            ), 0.0, 1.0)
            if np.count_nonzero(probability > 0.5) >= 16:
                detected += 1
            else:
                probability.fill(0.0)
            masks.append(np.rint(np.clip((probability - 0.03) / 0.92, 0.0, 1.0) * 255).astype(np.uint8))
            if index == 0 or (index + 1) % max(1, len(frames) // 20) == 0 or index + 1 == len(frames):
                progress(82 + round((index + 1) / len(frames) * 6), f"quality 人物分割 {index + 1}/{len(frames)} 帧")
    finally:
        del model
        torch.cuda.empty_cache()
    if detected == 0:
        raise ValueError("没有识别到人物，请使用人物清晰的视频或关闭人物遮罩")
    return np.stack(masks, axis=0)
