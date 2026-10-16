"""从真实 Qwen 项目组装隔离后端；不复制模型、不修改原运行时。"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def prepare(qwen_root: Path, root: Path) -> dict:
    qwen_root = qwen_root.resolve()
    source = qwen_root / "ComfyUI"
    python = qwen_root / ".venv/Scripts/python.exe"
    if not python.is_file():
        python = qwen_root / "runtime/python/python.exe"
    required = [
        source / "main.py",
        python,
        source / "models/diffusion_models/qwen-image-2.1-UC-Q6_K.gguf",
        source / "models/text_encoders/qwen3vl_8b_int8_convrot.safetensors",
        source / "models/vae/qwen_image_2.1_vae_bf16.safetensors",
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError("Qwen 项目缺少必要文件：" + "、".join(missing))
    target = root / ".tmp/image-studio-demo/ComfyUI"
    target.mkdir(parents=True, exist_ok=True)
    excluded = {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        "models",
        "input",
        "output",
        "user",
        "temp",
        "web",
        "tests-unit",
        "tests",
        "node_modules",
        ".cache",
    }

    def ignore(path, names):
        skipped = (
            excluded
            if Path(path) == source
            else {".git", "__pycache__", ".pytest_cache", "node_modules", ".cache"}
        )
        return [name for name in names if name in skipped]

    shutil.copytree(source, target, dirs_exist_ok=True, ignore=ignore)
    # 加载已验证的 H3 插件副本，避免 ComfyUI 向原项目插件目录写入缓存。
    for name in (
        "H3-Optimizations",
        "h3_generation_diagnostics",
        "minimax_unbounded_scheduler",
        "minimax_clone_depth_control",
    ):
        plugin = root / "vendor/ComfyUI/custom_nodes" / name
        if plugin.is_dir():
            shutil.copytree(
                plugin,
                target / "custom_nodes" / name,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns(".git", "__pycache__"),
            )
    model_paths = {
        "qwen": {
            "base_path": str(source),
            "diffusion_models": "models/diffusion_models",
            "text_encoders": "models/text_encoders",
            "vae": "models/vae",
        },
        "h3": {
            "base_path": str(root / "vendor/ComfyUI"),
            "diffusion_models": "models/diffusion_models",
            "text_encoders": "models/text_encoders",
            "vae": "models/vae",
            "loras": "models/loras",
            "controlnet": "models/controlnet",
        },
    }
    config = target.parent / "model-paths.json"
    config.write_text(
        json.dumps(model_paths, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    receipt = {
        "comfy_dir": str(target),
        "python": str(python),
        "model_paths": str(config),
        "qwen_root": str(qwen_root),
    }
    (target.parent / "source.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--qwen-root",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "qwen2.1",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.qwen_root, Path(__file__).resolve().parents[1]),
            ensure_ascii=False,
        )
    )
