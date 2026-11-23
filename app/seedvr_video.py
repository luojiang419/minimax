"""独立 SeedVR2 视频增强，保留原帧率和音轨；与生成任务共用 GPU 锁。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path


def output_video(history, directory):
    directory = Path(directory).resolve()
    item = next((item for row in history.get('outputs', {}).values() for key in ('images', 'videos', 'gifs')
                 for item in row.get(key, []) if item.get('type') == 'output' and str(item.get('filename', '')).endswith('.mp4')), None)
    if not item:
        raise RuntimeError('SeedVR2 没有登记视频输出')
    output = (directory/item.get('subfolder', '')/item['filename']).resolve()
    if not output.is_relative_to(directory) or not output.is_file():
        raise ValueError('SeedVR2 视频输出路径无效')
    return output


def run(source, target, settings, *, root, emit=lambda *_: None):
    from .moss_runtime import MossClient
    from .workflow_center import Center
    center = Center(root)
    resources = center.resources()
    for id in ('seed3fp8', 'seed-vae'):
        if not resources.get(id, {}).get('ready'):
            raise ValueError('SeedVR2 缺少已登记模型：' + id)
    ffprobe = Path(root)/'runtime/ffmpeg/ffprobe.exe'
    executable = str(ffprobe) if ffprobe.is_file() else shutil.which('ffprobe')
    result = subprocess.run([executable, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
        '-of', 'json', str(source)], capture_output=True, text=True, check=True, timeout=30,
        **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}))
    info = json.loads(result.stdout)['streams'][0]
    width, height = info['width']*2, info['height']*2
    token = uuid.uuid4().hex
    client = MossClient(root)
    base = Path(root)/'outputs/runtime/moss-backend'
    temporary_input = base/'input'/('seedvr-'+token+'.mp4')
    ready = False
    try:
        client.ensure_running()
        ready = True
        shutil.copy2(source, temporary_input)
        graph = {
            '1': {'class_type': 'LoadVideo', 'inputs': {'file': temporary_input.name}},
            '2': {'class_type': 'GetVideoComponents', 'inputs': {'video': ['1', 0]}},
            '3': {'class_type': 'SeedVR2LoadDiTModel', 'inputs': {'model': Path(resources['seed3fp8']['path']).name,
                'device': 'cuda:0', 'blocks_to_swap': 16, 'swap_io_components': False, 'offload_device': 'cpu',
                'cache_model': False, 'attention_mode': 'sdpa'}},
            '4': {'class_type': 'SeedVR2LoadVAEModel', 'inputs': {'model': Path(resources['seed-vae']['path']).name,
                'device': 'cuda:0', 'encode_tiled': True, 'encode_tile_size': 512, 'encode_tile_overlap': 64,
                'decode_tiled': True, 'decode_tile_size': 512, 'decode_tile_overlap': 64, 'tile_debug': 'false',
                'offload_device': 'cpu', 'cache_model': False}},
            '5': {'class_type': 'SeedVR2VideoUpscaler', 'inputs': {'image': ['2', 0], 'dit': ['3', 0], 'vae': ['4', 0],
                'seed': 0, 'resolution': min(width, height), 'max_resolution': max(width, height), 'batch_size': 1,
                'uniform_batch_size': False, 'color_correction': 'lab', 'temporal_overlap': 0, 'prepend_frames': 0,
                'input_noise_scale': 0, 'latent_noise_scale': 0, 'offload_device': 'cpu', 'enable_debug': False}},
            '6': {'class_type': 'CreateVideo', 'inputs': {'images': ['5', 0], 'audio': ['2', 1], 'fps': ['2', 2]}},
            '7': {'class_type': 'SaveVideo', 'inputs': {'video': ['6', 0], 'filename_prefix': 'SeedVR2/'+token,
                'format': 'mp4', 'codec': 'h264'}},
        }
        receipt = base/'receipts'/(token+'.json')
        receipt.parent.mkdir(parents=True, exist_ok=True)
        submitted = client._post_json('/prompt', json.dumps({'prompt': graph, 'client_id': token}).encode())
        prompt_id = submitted['prompt_id']
        emit(5, 'SeedVR2 正在逐帧增强，原帧率和音轨保留')
        deadline = time.monotonic()+7200
        while time.monotonic() < deadline:
            history = client._get_json('/history/'+prompt_id).get(prompt_id)
            if history:
                receipt.write_text(json.dumps({'prompt_id': prompt_id, 'source': str(source), 'graph': graph, 'history': history},
                                             ensure_ascii=False, indent=2), encoding='utf-8')
                if history['status']['status_str'] != 'success':
                    raise RuntimeError('SeedVR2 执行失败：'+str(history['status']))
                break
            time.sleep(.5)
        else:
            client.cancel_prompt(prompt_id)
            raise TimeoutError('SeedVR2 视频增强超时')
        output = output_video(history, base/'output')
        shutil.copy2(output, target)
        emit(100, 'SeedVR2 视频增强完成')
    finally:
        temporary_input.unlink(missing_ok=True)
        try:
            if ready:
                client.release_models_for_switch()
        finally:
            client._startup_executor.shutdown(wait=False)
