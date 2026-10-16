"""迁入 Qwen 权重，在原 H3 核心上组装定向兼容候选；不升级整套核心。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from apply_qwen21_backport import apply_backport

ROOT = Path(__file__).resolve().parents[1]
MODELS = (
    "diffusion_models/qwen-image-2.1-UC-Q6_K.gguf",
    "text_encoders/qwen3vl_8b_int8_convrot.safetensors",
    "vae/qwen_image_2.1_vae_bf16.safetensors",
)
SKIP = {".git", "__pycache__", ".pytest_cache", "node_modules", ".cache"}
ROOT_SKIP = SKIP | {"models", "input", "output", "user", "temp", ".venv", "web", "tests", "tests-unit"}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(qwen: Path, staging: Path, root: Path = ROOT) -> dict:
    source = qwen.resolve() / "ComfyUI"
    staging = staging.resolve()
    if staging.exists():
        raise FileExistsError(f"请使用全新暂存目录：{staging}")
    for relative in ("main.py", "custom_nodes/ComfyUI-GGUF/__init__.py", *("models/" + p for p in MODELS)):
        if not (source / relative).is_file():
            raise FileNotFoundError(source / relative)
    target = root / "vendor/ComfyUI"
    models = []
    for relative in MODELS:
        src, dst = source / "models" / relative, target / "models" / relative
        digest = sha256(src)
        if dst.exists() and sha256(dst) != digest:
            raise FileExistsError(f"目标存在不同权重，保留原文件：{dst}")
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            temporary = dst.with_name(dst.name + ".qwen-copying")
            print(f"复制模型：{relative} ({src.stat().st_size} bytes)", flush=True)
            shutil.copyfile(src, temporary)
            if sha256(temporary) != digest:
                raise ValueError(f"模型复制校验失败：{relative}")
            temporary.replace(dst)
        models.append({"path": relative, "bytes": dst.stat().st_size, "sha256": digest})
    staging.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(target, staging, ignore=lambda p, names: [
        n for n in names if n in (ROOT_SKIP if Path(p) == target else SKIP)
    ])
    shutil.copytree(source / "custom_nodes/ComfyUI-GGUF", staging / "custom_nodes/ComfyUI-GGUF",
                    dirs_exist_ok=True, ignore=shutil.ignore_patterns(*SKIP))
    compatibility = apply_backport(staging)
    receipt = {"qwen_source": str(source), "candidate": str(staging), "models": models,
               "compatibility": compatibility}
    (staging.parent / "migration.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--qwen-root", type=Path, required=True)
    parser.add_argument("--staging", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.qwen_root, args.staging), ensure_ascii=False, indent=2))
