"""服务器助手来源与提示词优化的独立并发分配。供应商密钥始终留在配置主机。"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
import threading
import base64

_executing = ContextVar('lan_assistant_executing', default=False)
_runtime = None


def bind(runtime):
    global _runtime
    _runtime = runtime


@contextmanager
def local_execution():
    token = _executing.set(True)
    try:
        yield
    finally:
        _executing.reset(token)


def route_prompt(request):
    if _runtime is None or _executing.get():
        return None
    if _runtime.config.data['server'] or (_runtime.config.data['server_enabled'] and _runtime.configured_nodes()):
        return _runtime.assistants.optimize(request)
    return None


def route_image(prompt, references, **options):
    if _runtime is None or _executing.get() or not _runtime.config.data['server_enabled'] or not _runtime.configured_nodes():
        return None
    from .assistant_settings import load_assistant_settings
    if not load_assistant_settings(_runtime.root / 'config/assistant-settings.json')['enabled']:
        return None
    return _runtime.assistants.optimize_image(prompt, references, options)


def optimization_available():
    if _runtime is None or not _runtime.config.data['server_enabled'] or not _runtime.configured_nodes():
        return None
    from .assistant_settings import load_assistant_settings
    return load_assistant_settings(_runtime.root / 'config/assistant-settings.json')['enabled'] and bool(_runtime.assistants.candidates())


class AssistantBalancer:
    def __init__(self, runtime):
        self.runtime = runtime
        self.lock = threading.Lock()
        self.active = Counter()
        self.turn = 0

    def candidates(self):
        runtime = self.runtime
        nodes = runtime.configured_nodes()
        candidates = []
        for node in nodes:
            info = runtime.node_info(node)
            if info.get('assistant_available'):
                candidates.append({**node, 'info': info})
        # 算力节点配置了助手时优先交给节点；无节点助手才使用服务器自己的配置。
        if not candidates and runtime.local_assistant_info()['enabled']:
            candidates.append({'base_url': '', 'device_name': runtime.config.data['device_name']})
        return candidates

    @contextmanager
    def reserve(self):
        candidates = self.candidates()
        if not candidates:
            raise ValueError('服务器及算力节点尚未配置可用的 AI 助手')
        with self.lock:
            score = lambda node: self.active[node['base_url']] + node.get('info', {}).get('assistant_running', 0)
            lowest = min(score(node) for node in candidates)
            free = [node for node in candidates if score(node) == lowest]
            node = free[self.turn % len(free)]
            self.turn += 1
            self.active[node['base_url']] += 1
        try:
            yield node
        finally:
            with self.lock:
                self.active[node['base_url']] -= 1

    def optimize(self, request):
        runtime = self.runtime
        server = runtime.config.data['server']
        # 客户端提交的供应商/模型/密钥都不能改变服务器所用的助手。
        request = {key: value for key, value in request.items()
                   if key not in {'providerId', 'baseUrl', 'apiKey', 'encryptedKey', 'model', 'apiType'}}
        if server:
            return runtime.rpc(server, '/api/lan/assistant/optimize', request)
        from .assistant_settings import load_assistant_settings
        if not load_assistant_settings(runtime.root / 'config/assistant-settings.json')['enabled']:
            raise ValueError('服务器 AI 助手已关闭')
        request = runtime.resolve_assistant_materials(request)
        with self.reserve() as node:
            if node['base_url']:
                result = runtime.rpc(node, '/api/lan/worker/optimize', request)
            else:
                from .prompt_optimizer import optimize_preferred_prompt
                with local_execution():
                    result = optimize_preferred_prompt(request)
            result.setdefault('optimizer', {}).update(execution_device=node['device_name'],
                                                      execution_node=node['base_url'] or runtime.config.data['device_id'])
            return result

    def optimize_image(self, prompt, references, options):
        with self.reserve() as node:
            if node['base_url']:
                result = self.runtime.rpc(node, '/api/lan/worker/optimize-image', {
                    'prompt': prompt, 'references': [base64.b64encode(reference).decode() for reference in references],
                    'options': {**options, 'mask': base64.b64encode(options['mask']).decode() if options.get('mask') else None}})
            else:
                from .image_prompt_optimizer import optimize_image_prompt
                with local_execution():
                    result = optimize_image_prompt(prompt, references, **options)
            result.setdefault('optimizer', {}).update(execution_device=node['device_name'])
            return result

    def chat(self, request):
        runtime = self.runtime
        if runtime.config.data['server']:
            return runtime.rpc(runtime.config.data['server'], '/api/lan/assistant/chat',
                               {'messages': request.get('messages', [])})
        from .prompt_optimizer import load_assistant_providers, _decrypt_assistant_key, _provider_completion
        from .assistant_settings import load_assistant_settings
        if not load_assistant_settings(runtime.root / 'config/assistant-settings.json')['enabled']:
            raise ValueError('服务器 AI 助手已关闭')
        providers = load_assistant_providers(runtime.root / 'config/assistant-providers.json')
        if not providers:
            raise ValueError('服务器尚未配置 AI 助手')
        provider = providers[0]
        # 聊天只使用服务器自身的配置；生成任务优化另由节点负载均衡。
        complete = _provider_completion(provider, _decrypt_assistant_key(provider['encryptedKey']))
        return complete('chat', {'messages': request.get('messages', [])}, False)
