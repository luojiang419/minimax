"""桌面与浏览器共用的本地助手管理命令（由已有主机设置权限保护）。"""
import json
from . import local_assistant_models as models, local_assistant_runtime as runtime

LOCAL_BASE = 'local://assistant'


def catalog(refresh=False):
    result = models.catalog(refresh)
    config = runtime.settings()
    device = result['runtime'].get('device_name')
    gpu = result['runtime']
    vram = models.gpu_runtime.model_vram(device) if device or not gpu['ready'] else None
    if vram:
        context = config['context_tokens'] or runtime.CONTEXT
        assets = {row['id']: row for row in result['models']}
        groups = {}
        for row in result['models']:
            family = row.get('version_group')
            if not family:
                continue
            weights = row['size'] + sum(assets[key]['size'] for key in row['dependencies'])
            # GGUF 权重、配套投影器、上下文和推理缓冲的保守估算。
            estimate = weights + max(1024**3, weights // 10) + context * 64 * 1024
            total = vram['total_bytes']
            status = 'insufficient' if estimate > total else 'tight' if estimate + 512 * 1024**2 > total else 'fits'
            row['vram_fit'] = {'status': status, 'estimated_bytes': estimate}
            if status == 'fits':
                groups.setdefault(family, []).append(row)
        for family, candidates in groups.items():
            recommended = next((row for row in candidates if row['id'] == family), None)
            if recommended is None:
                recommended = max(candidates, key=lambda row: row['size'])
            recommended['vram_fit']['status'] = 'recommended'
    return {**result, 'config': config, 'inference': runtime.status(), 'vram': vram}


def chat(request):
    messages = request.get('messages')
    if not isinstance(messages, list) or not messages or len(messages) > 200:
        raise ValueError('本地助手需要 1–200 条消息')
    if len(json.dumps(messages, ensure_ascii=False)) > 2000000:
        raise ValueError('对话数据超过 200 万字符，请分批处理；原文未截断')
    return runtime.complete(request.get('model'), messages)


def execute(request):
    action = request.get('action', 'catalog')
    if action == 'catalog':
        return catalog(request.get('refresh') is True)
    if action == 'status':
        return runtime.status()
    if action == 'load':
        return runtime.load(request.get('model'))
    if action == 'config':
        return runtime.save_settings(request)
    if action == 'add_directory':
        models.add_directory(request.get('path', ''))
        return catalog(True)
    if action == 'download':
        if request.get('include_dependencies') is True:
            return models.download_bundle(request.get('id'))
        models.start_download(request.get('id'))
        return {'accepted': True}
    if action == 'cancel':
        if request.get('include_dependencies') is True:
            return models.cancel_bundle(request.get('id'))
        models.cancel_download(request.get('id'))
        return {'accepted': True}
    if action == 'delete':
        return models.delete_copy(request.get('id'))
    if action == 'release':
        from .config import OUTPUT_DIR
        from .local_assistant_residency import release
        release(OUTPUT_DIR)
        return runtime.close()
    if action == 'chat':
        return chat(request)
    raise ValueError('未知本地助手操作')
