"""MiniMax Image 定向兼容层安装；在共用GPU锁内、启动后端前调用。"""
import hashlib
import json
import shutil
from pathlib import Path

def install(root, comfy_dir):
    payload=Path(root)/'comfy_extensions/minimax_image_compat'
    manifest=json.loads((payload/'manifest.json').read_text(encoding='utf-8'))
    changed=[]
    for item in manifest['files']:
        source=payload/item['path'];target=Path(comfy_dir)/item['path']
        if hashlib.sha256(source.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('MiniMax Image兼容层校验失败')
        if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest()!=item['sha256']:changed.append((source,target))
    for source,target in changed:
        backup=Path(root)/'backup/v059-minimax-image-core'/target.relative_to(comfy_dir)
        if target.exists() and not backup.exists():backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,backup)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
    return bool(changed)


def prepare_models(root, emit=lambda *_: None):
    import importlib.util
    script=Path(root)/'scripts/download_minimax_image.py'
    spec=importlib.util.spec_from_file_location('minimax_image_download',script)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    # 完整下载时验证SHA；推理前检查尺寸，避免每次生成扫描十几GB。
    for relative,size,sha in module.FILES:
        target=Path(root)/'vendor/ComfyUI/models'/relative
        if not target.exists() or target.stat().st_size!=size:
            emit(0, '从魔搭准备 MiniMax Image 量化模型')
            module.download(relative,size,sha)
