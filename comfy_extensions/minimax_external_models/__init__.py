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


class MiniMaxLocalFlorence2:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'model_directory': ('STRING',), 'precision': (['fp16', 'bf16', 'fp32'],)}}

    RETURN_TYPES = ('FL2MODEL',)
    FUNCTION = 'load'
    CATEGORY = 'MiniMax'

    def load(self, model_directory, precision):
        import importlib
        import nodes
        import torch
        path = entries('llm_directories').get(model_directory)
        if not path or not Path(path).is_dir() or not (Path(path) / 'model.safetensors').is_file():
            raise ValueError('Florence 模型目录未登记或已失效，请重新识别原文件位置')
        provider = nodes.NODE_CLASS_MAPPINGS.get('DownloadAndLoadFlorence2Model')
        if provider is None:
            raise ValueError('扩展环境缺少 Florence2 节点')
        module = importlib.import_module(provider.__module__)
        dtype = {'fp16': torch.float16, 'bf16': torch.bfloat16, 'fp32': torch.float32}[precision]
        patcher, processor = module.load_florence2(str(path), dtype)
        return ({'patcher': patcher, 'processor': processor, 'dtype': dtype},)


NODE_CLASS_MAPPINGS = {'MiniMaxExternalModels': MiniMaxExternalModels, 'MiniMaxLocalFlorence2': MiniMaxLocalFlorence2}
