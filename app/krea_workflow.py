"""Krea-2 Turbo 原生工作流；参数依据 Comfy-Org 官方 Krea-2 blueprints。"""
from __future__ import annotations

MODEL = 'krea2_turbo_fp8_scaled.safetensors'
CLIP = 'qwen3vl_4b_fp8_scaled.safetensors'
VAE = 'qwen_image_vae.safetensors'


def comfy_prompt(prompt, width, height, steps, seed, reference_names, *, native_references=True):
    graph = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': MODEL, 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': CLIP, 'type': 'krea2', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': VAE}},
        '4': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['2', 0], 'text': prompt}},
        '5': {'class_type': 'EmptyLatentImage', 'inputs': {'width': width, 'height': height, 'batch_size': 1}},
        '6': {'class_type': 'KSampler', 'inputs': {'model': ['1', 0], 'positive': ['4', 0], 'negative': ['10', 0],
             'latent_image': ['5', 0], 'seed': seed, 'steps': steps, 'cfg': 1.0,
             'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0}},
        '7': {'class_type': 'VAEDecode', 'inputs': {'samples': ['6', 0], 'vae': ['3', 0]}},
        '8': {'class_type': 'SaveImage', 'inputs': {'images': ['7', 0], 'filename_prefix': 'Krea2_Studio'}},
        '10': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['4', 0]}},
    }
    if reference_names:
        if len(reference_names) > 3:
            raise ValueError('Krea2 支持最多 3 张风格参考图')
        graph['4'] = {'class_type': 'TextEncodeQwenImageEditPlus', 'inputs': {
            'clip': ['2', 0], 'vae': ['3', 0], 'prompt': prompt}}
        for index, name in enumerate(reference_names, 1):
            node = str(20 + index)
            graph[node] = {'class_type': 'LoadImage', 'inputs': {'image': name}}
            graph['4']['inputs'][f'image{index}'] = [node, 0]
        graph['11'] = {'class_type': 'FluxKontextMultiReferenceLatentMethod', 'inputs': {
            'conditioning': ['4', 0], 'reference_latents_method': 'index_timestep_zero'}}
        graph['12'] = {'class_type': 'ModelSamplingFlux', 'inputs': {
            'model': ['1', 0], 'max_shift': 1.15, 'base_shift': 0.5, 'width': width, 'height': height}}
        graph['6']['inputs'].update(model=['12', 0], positive=['11', 0])
        graph['10']['inputs']['conditioning'] = ['11', 0]
    return graph
