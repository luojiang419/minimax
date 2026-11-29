"""把本次发现的优云共享组件登记为独立别名，不复制权重或覆盖已有引用。"""
import json
from pathlib import Path

COMFY = Path('/root/ComfyUI')
ROOT = Path(__file__).resolve().parents[3]
ASSETS = {
    'diffusion_models/Youyun360/minimax_h3_image_pruned_w4a8.safetensors':
        '/model/ModelScope/Comfy-Org/MiniMax-H3-Image/diffusion_models/minimax_h3_image_pruned_w4a8.safetensors',
    'vae/Youyun360/minimax_h3_image_vae_fp16.safetensors':
        '/model/ModelScope/Comfy-Org/MiniMax-H3-Image/vae/minimax_h3_image_vae_fp16.safetensors',
    'loras/Youyun360/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors':
        '/model/ModelScope/lightx2v/Minimax-h3-Turbo/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors',
    'loras/Youyun360/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors':
        '/model/ModelScope/lightx2v/Minimax-h3-Turbo/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors',
}
receipt = []
for relative, filename in ASSETS.items():
    source = Path(filename)
    stat = source.stat()
    target = COMFY / 'models' / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        assert target.resolve() == source.resolve(), target
    else:
        target.symlink_to(source)
    receipt.append({'relative': relative, 'source': filename, 'bytes': stat.st_size})
path = ROOT / 'outputs/youyun360/public-model-links.json'
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
print(json.dumps(receipt, ensure_ascii=False))
