"""Z-Image Turbo 文生图与单图参考图工作流。"""


def comfy_prompt(prompt, width, height, steps, seed, reference_names, **kwargs):
    if len(reference_names) > 1:
        raise ValueError('ZImage 支持最多 1 张参考图')
    graph = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'z_image_turbo_bf16.safetensors', 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen_3_4b_fp8_mixed.safetensors', 'type': 'lumina2', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'ae.safetensors'}},
        '4': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['2', 0], 'text': prompt}},
        '5': {'class_type': 'EmptySD3LatentImage', 'inputs': {'width': width, 'height': height, 'batch_size': 1}},
        '6': {'class_type': 'KSampler', 'inputs': {'model': ['11', 0], 'positive': ['4', 0], 'negative': ['10', 0],
              'latent_image': ['5', 0], 'seed': seed, 'steps': steps, 'cfg': 1.0, 'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0}},
        '7': {'class_type': 'VAEDecode', 'inputs': {'samples': ['6', 0], 'vae': ['3', 0]}},
        '8': {'class_type': 'SaveImage', 'inputs': {'images': ['7', 0], 'filename_prefix': 'ZImage_Studio'}},
        '10': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['4', 0]}},
        '11': {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': ['1', 0], 'shift': 3.0}},
    }
    if reference_names:
        graph['20'] = {'class_type': 'LoadImage', 'inputs': {'image': reference_names[0]}}
        graph['21'] = {'class_type': 'ImageScale', 'inputs': {
            'image': ['20', 0], 'upscale_method': 'lanczos', 'width': width, 'height': height, 'crop': 'center'}}
        graph['22'] = {'class_type': 'VAEEncode', 'inputs': {'pixels': ['21', 0], 'vae': ['3', 0]}}
        graph['6']['inputs'].update(latent_image=['22', 0], denoise=0.72)
    return graph
