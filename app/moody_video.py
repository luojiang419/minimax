"""Moody Video Upscale + FPS Boost：原图 Lanczos → RIFE → FPS/音轨变速链路。"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import quote

DEFAULTS = {'scale': 1.75, 'multiplier': 4, 'speed': 1.0}
REQUIRED_NODES = ('MiniMaxLocalRIFE', 'RIFE VFI', 'VHS_VideoCombine', 'SimpleMath+')
LINUX_NODES = ('MiniMaxMoodyGPU', 'RIFE VFI', 'VHS_VideoCombine', 'SimpleMath+')

def install_linux_gpu_node(root, comfy):
    relative = Path('minimax_moody_gpu/__init__.py')
    source = root / 'comfy_extensions' / relative
    target = comfy / 'custom_nodes' / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    content = source.read_bytes()
    if not target.is_file() or target.read_bytes() != content:
        target.write_bytes(content)



def linux_runtime_ready():
    from .comfy_client import ComfyClient
    client = ComfyClient()
    try:
        return all(name in client._get_json('/object_info/' + quote(name, safe=''), timeout=2)
                   for name in LINUX_NODES)
    except (OSError, ValueError):
        return False
    finally:
        client._startup_executor.shutdown(wait=False)


def parameters(value=None):
    value = value or {}
    result = {key: value.get(key, default) for key, default in DEFAULTS.items()}
    for key, low, high in [('scale', 1, 4), ('multiplier', 2, 8), ('speed', .25, 4)]:
        number = result[key]
        if isinstance(number, bool) or not isinstance(number, (float, int)) or not math.isfinite(number) or not low <= number <= high:
            raise ValueError('Moody 放大补帧参数超出范围：' + key)
    if int(result['multiplier']) != result['multiplier']:
        raise ValueError('补帧倍数必须为整数')
    result['multiplier'] = int(result['multiplier'])
    return result


def build(root, input_name, model_alias, values, prefix):
    graph = json.loads((Path(root) / 'app/workflow_templates/moody-fps.json').read_text(encoding='utf-8'))
    graph['1']['inputs']['file'] = input_name
    graph['42']['inputs']['scale_by'] = values['scale']
    graph['10']['inputs']['value'] = values['multiplier']
    graph['62']['inputs']['value'] = values['speed']
    graph['2']['class_type'] = 'MiniMaxLocalRIFE'
    graph['2']['inputs']['model_alias'] = model_alias
    # 音轨在导出阶段按同一 speed 变速并复用，兼容原片没有音轨的情况。
    graph['3']['inputs'].pop('audio', None)
    graph['3']['inputs']['filename_prefix'] = prefix
    for key in ('55', '57', '58'):
        graph.pop(key, None)
    return graph


def build_linux(root, input_name, model_path, values, prefix):
    graph = build(root, input_name, '', values, prefix)
    graph['2'] = {'class_type': 'MiniMaxMoodyGPU', 'inputs': {
        'frames': ['4', 0], 'model_path': str(model_path),
        'scale': values['scale'], 'multiplier': ['10', 0],
    }}
    del graph['42']
    return graph


def run(source, target, settings, *, root, emit=lambda *_: None):
    from .workflow_center import Center
    values = parameters(settings.get('moody_fps'))
    center = Center(root)
    resource = center.resources().get('rife49', {})
    path = Path(resource.get('path') or '')
    if not resource.get('ready') or hashlib.sha256(path.read_bytes()).hexdigest() != resource['sha256']:
        raise ValueError('缺少已校验的 RIFE 4.9 权重，请在模型资源中补齐')
    base = Path(root) / 'outputs/runtime/workflow-backend'
    linux = sys.platform == 'linux'
    if linux:
        from .config import COMFY_INPUT_DIR, COMFY_OUTPUT_DIR
        from .comfy_client import ComfyClient
        client = ComfyClient()
        input_dir, output_dir = COMFY_INPUT_DIR, COMFY_OUTPUT_DIR
    else:
        from .workflow_runtime import RecipeClient
        client = RecipeClient(root)
        input_dir, output_dir = base / 'input', base / 'output'
    try:
        emit(0, '正在准备 Moody 原工作流的放大和补帧节点')
        client.ensure_running()
        info = client._get_json('/object_info')
        required_nodes = LINUX_NODES if linux else REQUIRED_NODES
        missing = [name for name in required_nodes if name not in info]
        if missing:
            raise ValueError('Moody 放大补帧节点未就绪：' + '、'.join(missing))
        token = uuid.uuid4().hex
        input_file = input_dir / ('moody-' + token + '.mp4')
        shutil.copy2(source, input_file)
        prefix = 'MoodyFPS/' + token
        if linux:
            graph = build_linux(root, input_file.name, path, values, prefix)
        else:
            from .external_models import alias_path
            graph = build(root, input_file.name, alias_path('rife', str(path), root), values, prefix)
        receipt = base / 'receipts' / (token + '.json')
        receipt.parent.mkdir(parents=True, exist_ok=True)
        submitted = client._post_json('/prompt', json.dumps({'prompt': graph, 'client_id': token}).encode())
        prompt_id = submitted['prompt_id']
        record = {'workflow': 'moody-fps', 'prompt_id': prompt_id, 'source': str(source), 'settings': values,
                  'model_sha256': resource['sha256'], 'graph': graph}
        receipt.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        try:
            deadline = time.monotonic() + 7200
            while time.monotonic() < deadline:
                history = client._get_json('/history/' + prompt_id).get(prompt_id)
                if history:
                    record['history'] = history
                    receipt.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
                    if history['status']['status_str'] != 'success':
                        raise RuntimeError('Moody 放大补帧执行失败：' + str(history['status']))
                    break
                time.sleep(.5)
            else:
                client.cancel_prompt(prompt_id)
                raise TimeoutError('Moody 放大补帧超时')
            output = next((item for row in history.get('outputs', {}).values() for key in ('gifs', 'videos', 'images')
                           for item in row.get(key, []) if str(item.get('filename', '')).endswith('.mp4') and item.get('type') == 'output'), None)
            if not output:
                raise RuntimeError('Moody 工作流没有登记视频输出')
            folder = output_dir.resolve()
            video = (folder / output.get('subfolder', '') / output['filename']).resolve()
            if not video.is_relative_to(folder) or not video.is_file():
                raise ValueError('Moody 工作流输出路径无效')
            ffmpeg = Path(root) / 'runtime/ffmpeg/ffmpeg.exe'
            if not ffmpeg.is_file():
                ffmpeg = shutil.which('ffmpeg')
            if not ffmpeg:
                raise RuntimeError('缺少 FFmpeg 音频适配程序')
            # Linux 原速时保留音频封包。变速及 Windows 沿用 AAC 导出。
            filters = []
            speed = values['speed']
            while speed > 2:
                filters.append('atempo=2'); speed /= 2
            while speed < .5:
                filters.append('atempo=0.5'); speed *= 2
            filters.append(f'atempo={speed:g}')
            audio_options = ['-c:a', 'copy'] if linux and values['speed'] == 1 else [
                '-filter:a', ','.join(filters), '-c:a', 'aac']
            command = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y', '-i', str(video), '-i', str(source),
                       '-map', '0:v:0', '-map', '1:a:0?', '-c:v', 'copy', *audio_options,
                       '-shortest', '-movflags', '+faststart', str(target)]
            emit(95, '补帧完成，正在按原工作流速度同步音轨')
            result = subprocess.run(command, capture_output=True, timeout=600,
                                    **({'creationflags': subprocess.CREATE_NO_WINDOW} if __import__('os').name == 'nt' else {}))
            if result.returncode:
                raise RuntimeError('Moody 音轨导出失败：' + result.stderr.decode(errors='replace')[-800:])
            record['output'] = str(target)
            receipt.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
            emit(100, 'Moody 放大补帧完成')
        finally:
            input_file.unlink(missing_ok=True)
    finally:
        client._startup_executor.shutdown(wait=False)
