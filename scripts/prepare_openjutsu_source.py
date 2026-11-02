"""从固定的已验证源码准备累计后端；不复制模型、媒体、用户配置或Git目录。"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def prepare(source: Path, existing: Path, target: Path) -> None:
    profile = json.loads((ROOT / 'scripts/openjutsu-runtime.json').read_text(encoding='utf-8'))
    if target.exists():
        raise FileExistsError('请使用新的隔离暂存目录：' + str(target))
    if '__version__ = "0.43.0"' not in (source / 'comfyui_version.py').read_text(encoding='utf-8'):
        raise ValueError('Openjutsu核心必须为已验证的0.43.0')
    ignored = shutil.ignore_patterns('.git', '.github', '__pycache__', '*.pyc', '*.safetensors', '*.pth', '*.pt', '*.onnx')
    excluded = {'models', 'input', 'output', 'temp', 'user', 'custom_nodes', '.git', '.github'}
    target.mkdir(parents=True)
    for item in source.iterdir():
        if item.name in excluded:
            continue
        if item.is_dir():
            shutil.copytree(item, target / item.name, ignore=ignored)
        elif item.suffix in {'.py', '.toml', '.ini'} or item.name in {'LICENSE', 'requirements.txt', 'README.md'}:
            shutil.copy2(item, target / item.name)
    for name in profile['nodes']:
        shutil.copytree(source / 'custom_nodes' / name, target / 'custom_nodes' / name, ignore=ignored)
    for name in ('H3-Optimizations', 'ComfyUI-GGUF', 'minimax_clone_depth_control', 'minimax_fasth3_vsa',
                 'minimax_unbounded_scheduler', 'minimax_canvas_loader', 'h3_generation_diagnostics', 'minimax_external_models'):
        shutil.copytree(existing / 'custom_nodes' / name, target / 'custom_nodes' / name, ignore=ignored)
    detection = target / 'comfy/model_detection.py'
    text = detection.read_text(encoding='utf-8')
    anchor = "        dit_config[\"gate_compress\"] = '{}blocks.0.attn.to_gate_compress.weight'.format(key_prefix) in state_dict_keys  # VSA-trained"
    if text.count(anchor) != 1:
        raise ValueError('新版VSA识别位置变化，停止准备')
    replacement = '''        gate_compress_count = sum('{}blocks.{}.attn.to_gate_compress.weight'.format(key_prefix, i) in state_dict_keys for i in range(dit_config["num_layers"]))
        if gate_compress_count not in (0, dit_config["num_layers"]):
            raise RuntimeError(f"MiniMax H3 checkpoint has incomplete VSA gate weights ({gate_compress_count}/{dit_config['num_layers']})")
        dit_config["gate_compress"] = gate_compress_count == dit_config["num_layers"]'''
    detection.write_text(text.replace(anchor, replacement), encoding='utf-8')
    # 保留工作台已发布的模块导入路径；新版原生实现使用自身缓存和VAE。
    for name in ('comfy/ldm/qwen_image21/cache.py', 'comfy/ldm/wan/qwen21_vae.py'):
        shutil.copy2(existing / name, target / name)
    from app.comfy_safety import install_input_safety
    from scripts.apply_h3_turing_compat import validate_compat_source
    install_input_safety(target)
    validate_compat_source(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-comfy', type=Path, required=True)
    parser.add_argument('--existing-comfy', type=Path, default=ROOT / 'vendor/ComfyUI')
    parser.add_argument('--target', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source_comfy.resolve(), args.existing_comfy.resolve(), args.target.resolve())
