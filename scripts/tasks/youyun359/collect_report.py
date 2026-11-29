"""收集本机优云模型来源、真实生成记录和最小验收摘要，不保存连接凭据。"""
import hashlib
import json
from pathlib import Path
import subprocess
import shutil
import urllib.request

ROOT = Path(__file__).resolve().parents[3]
RESULTS = ROOT / 'outputs/youyun359'
COMFY = Path('/root/ComfyUI')
MODELS = [
    'diffusion_models/qwen/qwen_image_2.1_int8_convrot.safetensors',
    'text_encoders/qwen3vl_8b_int8_convrot.safetensors',
    'vae/qwen_image_2.1_vae_bf16.safetensors',
    'diffusion_models/minimax/minimax_h3_fl2va_pruned_int8_convrot.safetensors',
    'diffusion_models/minimax/minimax_h3_ref2va_pruned_int8_convrot.safetensors',
    'text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
    'vae/minimax_h3_video_vae_fp16.safetensors',
    'vae/minimax_h3_audio_vae_fp32.safetensors',
    'LLM/Qwen3-VL-8B-Instruct-abliterated-v2.0.Q4_K_M.gguf',
]


def api(route):
    return json.load(urllib.request.urlopen('http://127.0.0.1:6006' + route))


inventory = []
for relative in MODELS:
    path = COMFY / 'models' / relative
    with path.open('rb') as source:
        magic = source.read(8).hex()
    inventory.append({'registered_path': relative, 'resolved_path': str(path.resolve()),
                      'bytes': path.stat().st_size, 'header_first_8_bytes': magic})
checks = {}
(RESULTS / 'artifacts').mkdir(exist_ok=True)
for name in ['qwen21', 'h3-standard', 'h3-sage_attention', 'qwen21-optimized', 'h3-sage-optimized']:
    result = json.loads((RESULTS / (name + '-result.json')).read_text())
    history = json.loads((RESULTS / (name + '-history.json')).read_text())
    graph = json.loads((RESULTS / (name + '-prompt.json')).read_text())
    checks[name] = {'status': result['status'], 'prompt_id': result['prompt_id'],
        'elapsed_seconds': result['elapsed_seconds'],
        'history_status': history['status']['status_str'],
        'cached_nodes': [m[1].get('nodes', []) for m in history['status']['messages'] if m[0] == 'execution_cached'],
        'sage': any(n['class_type'] == 'PathchSageAttentionKJ' for n in graph.values()),
        'outputs': [{k: v for k, v in item.items() if k != 'ffprobe'} for item in result['outputs']]}
    for item, source in zip(checks[name]['outputs'], result['outputs']):
        shutil.copy2(source['path'], RESULTS / 'artifacts' / Path(source['path']).name)
        if 'ffprobe' in source:
            item['streams'] = [{k: s[k] for k in ['codec_type', 'codec_name', 'width', 'height', 'duration', 'nb_frames', 'sample_rate', 'channels'] if k in s}
                               for s in source['ffprobe']['streams']]
assistant = json.loads((RESULTS / 'assistant-result.json').read_text())
log = (ROOT / 'logs/assistant-integration.log').read_text()
assistant['gpu_layers_evidence'] = [line for line in log.splitlines() if 'offloaded ' in line and 'layers to GPU' in line]
comfy_log = (COMFY / 'user/comfyui_6006.log').read_text()
report = {'date': '2026-11-29', 'deployment': str(ROOT), 'comfy': str(COMFY),
    'source_hashes': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in [
        'app/h3_workflow.py', 'app/qwen_workflow.py', 'app/qwen_node_profile.py', 'app/config.py',
        'scripts/tasks/youyun359/validate_server.py', 'scripts/tasks/youyun359/run.sh']},
    'comfy_commit': subprocess.check_output(['git', '-C', str(COMFY), 'rev-parse', 'HEAD'], text=True).strip(),
    'system': api('/system_stats'), 'model_inventory': inventory,
    'model_downloads': [], 'python_packages_installed': [],
    'generation_checks': checks, 'assistant': assistant,
    'sage_log_evidence': [line for line in comfy_log.splitlines() if 'Using sage attention mode:' in line],
    'final_queue': api('/queue'),
    'final_gpu': subprocess.check_output(['nvidia-smi', '--query-gpu=name,utilization.gpu,memory.used', '--format=csv'], text=True).strip(),
    'limitations': ['4步仅验证链路，不代表正式画质；H3可见欠采样纹理。',
                    '1秒请求按H3合法帧网格映射为39帧/1.625秒。',
                    '标准首跑与Sage热运行含不同加载/缓存状态，不能计算加速倍数。',
                    '已发现Ref2VA模型但未运行多参考、长视频或高分辨率测试。',
                    '本次复用现有ComfyUI，没有部署完整工作台Web，也没有验证公网端口映射。']}
(RESULTS / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'checks': {k: v['status'] for k, v in checks.items()},
                  'assistant': assistant['status'], 'report': str(RESULTS / 'report.json')}, ensure_ascii=False))
