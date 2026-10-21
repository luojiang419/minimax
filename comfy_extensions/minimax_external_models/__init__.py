"""仅把工作台确认过的外部文件映射到 ComfyUI，不复制权重、不遍历磁盘。"""
import json
import os
from pathlib import Path

import folder_paths

if not hasattr(folder_paths, '_minimax_external_originals'):
    folder_paths._minimax_external_originals = (folder_paths.get_filename_list, folder_paths.get_full_path)
_list, _full = folder_paths._minimax_external_originals
_registry = Path(os.environ.get('MINIMAX_PROJECT_ROOT', Path(__file__).resolve().parents[4])) / 'outputs/runtime/external-model-registry.json'
_stamp, _data = None, {}
_categories = {'unet': 'diffusion_models', 'unet_gguf': 'diffusion_models',
               'clip': 'text_encoders', 'clip_gguf': 'text_encoders'}


def entries(category):
    global _stamp, _data
    try:
        stat = _registry.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        if stamp != _stamp:
            _data = json.loads(_registry.read_text(encoding='utf-8'))
            _stamp = stamp
    except FileNotFoundError:
        _data, _stamp = {}, None
    return _data.get(_categories.get(category, category), {})


def get_filename_list(category):
    external = [name for name, path in entries(category).items() if Path(path).is_file()
                and (not category.endswith('_gguf') or name.lower().endswith('.gguf'))]
    return sorted(set(_list(category) + external))


def get_full_path(category, filename):
    if filename.startswith('external/'):
        path = entries(category).get(filename)
        return path if path and Path(path).is_file() else None
    return _full(category, filename)


folder_paths.get_filename_list = get_filename_list
folder_paths.get_full_path = get_full_path


class MiniMaxExternalModels:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {}}
    RETURN_TYPES = ('STRING',)
    FUNCTION = 'version'
    CATEGORY = 'MiniMax'

    def version(self):
        return ('1',)


NODE_CLASS_MAPPINGS = {'MiniMaxExternalModels': MiniMaxExternalModels}
