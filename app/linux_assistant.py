"""Linux CUDA 助手与平台公共 GGUF 目录，权重直接从公共挂载读取。"""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

PUBLIC_ROOT = Path('/.autodl-model/data')
MIN_MODEL_BYTES = 4*1024**3
MIN_GGUF_BYTES = 1024**2
QUANTIZATIONS = {0:'F32', 1:'F16', 2:'Q4_0', 3:'Q4_1', 7:'Q8_0', 8:'Q5_0', 9:'Q5_1',
                 10:'Q2_K', 11:'Q3_K_S', 12:'Q3_K_M', 13:'Q3_K_L', 14:'Q4_K_S',
                 15:'Q4_K_M', 16:'Q5_K_S', 17:'Q5_K_M', 18:'Q6_K', 30:'BF16'}


@lru_cache(maxsize=4)
def _device(binary, modified):
    result = subprocess.run([binary, '--list-devices'], capture_output=True, text=True, timeout=15)
    match = re.search(r'^\s*(CUDA\d+):\s*(.+?)\s*\(', result.stdout, re.M)
    return {'device':match[1], 'device_name':match[2]} if match else None


def runtime(root):
    binary = Path(os.getenv('MINIMAX_LLAMA_SERVER') or Path(root)/'vendor/clone-llama/llama-server')
    if not binary.is_file():
        return None
    device = _device(str(binary), binary.stat().st_mtime_ns)
    return {'path':str(binary), 'source':'Linux CUDA 推理组件', 'gpu':True, 'require_gpu':True,
            **device} if device else None


def runtime_options(root, model_path, read_info):
    template = read_info(Path(model_path), include_template=True).get('tokenizer.chat_template', '')
    forced = 'assistant\n<think>\n'
    if 'enable_thinking' in template or forced not in template:
        return []
    template = template.replace(forced, 'assistant\n<think>\n</think>\n\n')
    target = Path(root)/'outputs/runtime/assistant-templates'/(hashlib.sha256(template.encode()).hexdigest()+'.jinja')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(template, encoding='utf-8')
    return ['--chat-template-file', str(target)]


def discover(root, read_info):
    rows, projectors = [], []
    for folder, dirs, files in os.walk(PUBLIC_ROOT):
        for filename in files:
            path = Path(folder)/filename
            size = path.stat().st_size
            if size < MIN_GGUF_BYTES:
                continue
            with path.open('rb') as stream:
                if stream.read(4) != b'GGUF':
                    continue
            info = read_info(path)
            if info.get('general.architecture') == 'clip':
                projectors.append({'path':str(path),'size':size,'metadata':info})
                continue
            if size < MIN_MODEL_BYTES:
                continue
            if info.get('general.architecture') != 'qwen35' or info.get('general.size_label') != '27B':
                continue
            quantization = QUANTIZATIONS.get(info.get('general.file_type'), 'GGUF')
            name = str(info.get('general.name') or filename)
            base = str(info.get('general.base_model.0.name') or name)
            if re.fullmatch(r'[0-9a-f]{40}', name):
                name = f'{base} · 微调 {name[:8]}'
            family = re.search(r'Qwen\s*3\.[568]', base, re.I)
            rows.append({'id':'public-gguf-'+hashlib.sha256(str(path).encode()).hexdigest()[:20],
                         'name':f'{name} · {quantization}', 'path':str(path), 'size':size,
                         'architecture':'qwen35', 'source':'平台公共模型库', 'engine':'llama',
                         'ready':True, 'reason':'', 'downloadable':False, 'downloaded':True,
                         'deletable':False, 'managed_copy':False, 'recommended':False,
                         'version_group':(family[0].replace(' ','').lower()+'-27b-public') if family else None,
                         'version':quantization, 'dependencies':[], 'supports_vision':False,
                         'metadata':info})
    from .local_assistant_models import _vision_identity
    for row in rows:
        identity = _vision_identity(row['metadata'], Path(row['path']))
        matches = [p for p in projectors if identity & _vision_identity(p['metadata'],Path(p['path']))]
        if matches:
            projector = min(matches, key=lambda p:(p['size'],p['path']))
            row.update(mmproj=projector['path'],supports_vision=True,vision_ready=True)
    target = Path(root)/'outputs/runtime/linux-assistant-models.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({'models':rows,'projectors':projectors}, ensure_ascii=False, indent=2), encoding='utf-8')
    return rows


def models(root, read_info, refresh=False):
    cache = Path(root)/'outputs/runtime/linux-assistant-models.json'
    data = json.loads(cache.read_text(encoding='utf-8')) if cache.is_file() else {}
    rows = discover(root, read_info) if refresh or 'projectors' not in data else data['models']
    providers = Path(root)/'config/assistant-providers.json'
    preferred = next((p.get('defaultModel') for p in json.loads(providers.read_text(encoding='utf-8'))
                      if p.get('baseUrl') == 'local://assistant' and p.get('enabled', True)), None) if providers.is_file() else None
    return [{**row, 'recommended':row['id'] == preferred,
             'vision_ready':bool(row.get('mmproj') and Path(row['mmproj']).is_file())}
            for row in rows if Path(row['path']).is_file()]
