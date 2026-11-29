"""复用优云现有 ComfyUI 和共享库，逐项执行真实最小推理并保存证据。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
BASE = 'http://127.0.0.1:6006'
COMFY = Path('/root/ComfyUI')
RESULTS = ROOT / 'outputs/youyun359'
os.environ.update(MINIMAX_COMFY_DIR=str(COMFY), MINIMAX_COMFY_PORT='6006',
                  MINIMAX_DIFFUSION_MODEL='minimax/minimax_h3_fl2va_pruned_int8_convrot.safetensors',
                  MINIMAX_REFERENCE_DIFFUSION_MODEL='minimax/minimax_h3_ref2va_pruned_int8_convrot.safetensors')


def write(name, value):
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def api(route, data=None):
    request = urllib.request.Request(BASE + route,
        data=json.dumps(data).encode() if data is not None else None,
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=60) as response:
        content = response.read()
        return json.loads(content) if content else None


def run_graph(name, graph):
    write(name + '-prompt.json', graph)
    queue = api('/queue')
    if queue['queue_running'] or queue['queue_pending']:
        raise RuntimeError('后端有其他任务，请空闲后执行验证')
    start = time.monotonic()
    submitted = api('/prompt', {'prompt': graph, 'client_id': 'youyun359-validation'})
    write(name + '-submission.json', submitted)
    prompt_id = submitted['prompt_id']
    print(name, prompt_id, flush=True)
    while time.monotonic() - start < 1800:
        history = api('/history/' + prompt_id)
        if prompt_id in history:
            record = history[prompt_id]
            write(name + '-history.json', record)
            if record['status']['status_str'] != 'success':
                raise RuntimeError(json.dumps(record['status'], ensure_ascii=False))
            outputs = []
            for node in record['outputs'].values():
                for key, items in node.items():
                    if isinstance(items, list):
                        for item in items:
                            if isinstance(item, dict) and item.get('type') == 'output' and item.get('filename'):
                                path = COMFY / 'output' / item.get('subfolder', '') / item['filename']
                                with path.open('rb') as stream:
                                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                                details = {'path': str(path), 'bytes': path.stat().st_size, 'sha256': digest}
                                if path.suffix == '.png':
                                    from PIL import Image
                                    with Image.open(path) as image:
                                        image.load()
                                        details['size'] = image.size
                                        details['extrema'] = image.getextrema()
                                else:
                                    details['ffprobe'] = json.loads(subprocess.check_output(
                                        ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], text=True))
                                    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 'null', '-'], check=True)
                                outputs.append(details)
            if not outputs:
                raise RuntimeError('任务没有生成可验收的输出文件')
            result = {'status': 'passed', 'prompt_id': prompt_id,
                      'elapsed_seconds': round(time.monotonic() - start, 2), 'outputs': outputs}
            write(name + '-result.json', result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            return result
        time.sleep(3)
    raise TimeoutError(prompt_id)


def qwen(prompt=None, name='qwen21'):
    from app.qwen_workflow import comfy_prompt
    graph = comfy_prompt(prompt or 'A red apple on a wooden table, soft daylight, realistic photograph, no text.',
                         512, 512, 4, 35920261129, [])
    graph['1'] = {'class_type': 'UNETLoader', 'inputs': {
        'unet_name': 'qwen/qwen_image_2.1_int8_convrot.safetensors', 'weight_dtype': 'default'}}
    graph['2']['inputs']['clip_name'] = 'qwen3vl_8b_int8_convrot.safetensors'
    graph['7'] = {'class_type': 'VAEDecodeTiled', 'inputs': {
        'samples': ['6', 0], 'vae': ['3', 0], 'tile_size': 512, 'overlap': 64,
        'temporal_size': 64, 'temporal_overlap': 8}}
    run_graph(name, graph)


def h3(mode, prompt=None, name=None):
    from app.h3_workflow import build_prompt, sanitize_request
    request = sanitize_request({'mode': 'keyframes', 'prompt': prompt or
        'A red apple rests on a wooden table in soft daylight. Static camera. Quiet room ambience. No text.',
        'resolution': '0.2MP 16:9 - 608x352', 'duration': 1, 'steps': 4, 'seed': 35920261129})
    graph = build_prompt(request, acceleration_mode=mode, nsfw_enabled=False)
    # 本次只需四步，直接复用原生调度器，不安装工作台的不限步数扩展。
    graph['9']['class_type'] = 'BasicScheduler'
    run_graph(name or 'h3-' + mode, graph)


def assistant(*, prompt=None, family=None, generate=False):
    api('/free', {'unload_models': True, 'free_memory': True})
    import llama_cpp
    model = COMFY / 'models/LLM/Qwen3-VL-8B-Instruct-abliterated-v2.0.Q4_K_M.gguf'
    started = time.monotonic()
    llm = llama_cpp.Llama(model_path=str(model), n_gpu_layers=-1, n_ctx=8192,
                          n_batch=512, chat_format='chatml', verbose=True)
    results = {}
    tasks = [
        ('qwen21', '将“木桌上的红苹果，柔和日光”优化为一段用于Qwen Image 2.1的英文图片提示词。'),
        ('h3', '将“木桌上的红苹果，固定镜头，安静环境”优化为一段用于H3的英文视频提示词，描述1秒画面、镜头与环境声音。')]
    if family:
        tasks = [task for task in tasks if task[0] == family]
    for family, task in tasks:
        if prompt:
            task = f'将以下创意优化为用于 {family} 的英文提示词，保留原意：{prompt}'
        response = llm.create_chat_completion(messages=[
            {'role': 'system', 'content': 'You write concise image and video prompts. Preserve the user intent. Return only the English prompt. Do not include reasoning, headings, text overlays or new subjects.'},
            {'role': 'user', 'content': task}], max_tokens=384, temperature=0.3)
        results[family] = response
        content = response['choices'][0]['message']['content'].strip()
        if not content or response['choices'][0]['finish_reason'] != 'stop':
            raise RuntimeError('本地助手未返回完整提示词')
        (RESULTS / (family + '-optimized.txt')).write_text(content, encoding='utf-8')
        print(family, json.dumps(response, ensure_ascii=False), flush=True)
    llm.close()
    write('assistant-result.json', {'status': 'passed', 'model': str(model),
        'resolved_model': str(model.resolve()), 'elapsed_seconds': round(time.monotonic() - started, 2),
        'results': results})
    if generate:
        for family, response in results.items():
            content = response['choices'][0]['message']['content']
            if family == 'qwen21': qwen(content, 'qwen21-optimized')
            else: h3('sage_attention', content, 'h3-sage-optimized')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('check', choices=['qwen', 'standard', 'sage_attention', 'assistant'])
    parser.add_argument('--prompt', help='覆盖最小测试创意；assistant 模式会先优化')
    parser.add_argument('--family', choices=['qwen21', 'h3'], help='只优化指定模型家族')
    parser.add_argument('--generate', action='store_true', help='助手卸载后，把优化提示词交给生成模型验证')
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    if args.check == 'qwen': qwen(args.prompt)
    elif args.check == 'assistant': assistant(prompt=args.prompt, family=args.family, generate=args.generate)
    else: h3(args.check, args.prompt)
