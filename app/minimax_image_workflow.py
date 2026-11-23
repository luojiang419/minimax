"""本机16GB用 MiniMax H3 Image W4A8 原生工作流。"""
MODEL = 'minimax_h3_image_pruned_w4a8.safetensors'
CLIP = 'qwen3vl_32b_minimax_h3_int8_convrot.safetensors'
VAE = 'minimax_h3_image_vae_fp16.safetensors'
# 与 MiniMaxH3ImageConditioning 的 IMAGE_REF_VAE_MAX_SHORT_EDGE 保持一致。
REFERENCE_MAX_SHORT_EDGE = 2048

def comfy_prompt(prompt, width, height, steps, seed, reference_names, *, native_references=True):
    if len(reference_names) > 16:
        raise ValueError('MiniMax Image 最多支持16张参考图')
    import re
    prompt = re.sub(r'参考图\s*(\d+)', lambda m: '<Picture ' + m[1] + '>', prompt)
    if reference_names and '<Picture ' not in prompt:
        prompt = 'Edit <Picture 1>. ' + prompt
    g = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': MODEL, 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': CLIP, 'type': 'minimax', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': VAE}},
        '4': {'class_type': 'MiniMaxH3ImageConditioning', 'inputs': {'clip': ['2', 0], 'vae': ['3', 0], 'prompt': prompt, 'width': width, 'height': height}},
        '5': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['4', 0]}},
        '6': {'class_type': 'KSampler', 'inputs': {'model': ['1', 0], 'positive': ['4', 0], 'negative': ['5', 0], 'latent_image': ['4', 1], 'seed': seed, 'steps': 6, 'cfg': 1.0, 'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0}},
        '7': {'class_type': 'VAEDecode', 'inputs': {'samples': ['6', 0], 'vae': ['3', 0]}},
        '8': {'class_type': 'SaveImage', 'inputs': {'images': ['7', 0], 'filename_prefix': 'MiniMax_Image_Studio'}},
    }
    for i, name in enumerate(reference_names, 1):
        node = str(20+i)
        g[node] = {'class_type': 'LoadImage', 'inputs': {'image': name}}
        g['4']['inputs'][f'images.image_{i}'] = [node, 0]
    return g


def generation_size(width, height):
    """低分辨率请求仍在至少4MP画布采样，最后由服务按目标尺寸导出。"""
    scale=max(1.0,(4194304/(width*height))**0.5)
    return min(4096,max(64,round(width*scale/32)*32)),min(4096,max(64,round(height*scale/32)*32))
