"""桌面与浏览器共用的本地助手管理命令（由已有主机设置权限保护）。"""
import json
from . import local_assistant_models as models, local_assistant_runtime as runtime

LOCAL_BASE = 'local://assistant'


def catalog(refresh=False):
    return {**models.catalog(refresh), 'config': runtime.settings(), 'inference': runtime.status()}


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
        return runtime.close()
    if action == 'chat':
        return chat(request)
    raise ValueError('未知本地助手操作')
