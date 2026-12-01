"""服务器助手来源与提示词优化的独立并发分配。供应商密钥始终留在配置主机。

本地模型助手与生成共用所在设备的 GPU：同一设备一次只做一笔优化，设备正在生成或即将接收
排队中的生成任务时不分配优化，等其空闲后再继续。API 助手不占 GPU，保持并发。
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import threading
import base64
import time

_executing = ContextVar('lan_assistant_executing', default=False)
_runtime = None
# 服务器内短暂等待（远低于客户端经本机服务转发的 180 秒超时）；仍不空闲时返回“稍后重试”，
# 客户端显示等待原因并继续重试，生成多久都不会因请求超时而失败。
WAIT_SECONDS = 30
RETRY_AFTER = 3
BUSY_MESSAGE = 'AI 助手所在设备正在生成上一条任务，生成完成后自动继续优化提示词'


class AssistantBusy(RuntimeError):
    """本地模型助手所在设备暂不空闲；请求未执行，可安全重试。"""
    retry_after = RETRY_AFTER


def busy_response(exc):
    from fastapi.responses import JSONResponse
    return JSONResponse({'detail': str(exc) or BUSY_MESSAGE, 'retry_after': exc.retry_after}, status_code=409)


def uses_local_model(root) -> bool:
    """启用本地模型时优化只走本机 GGUF（见 load_assistant_providers）。"""
    from .prompt_optimizer import load_assistant_providers
    try:
        providers = load_assistant_providers(Path(root) / 'config/assistant-providers.json')
    except ValueError:
        return False
    return bool(providers) and providers[0]['baseUrl'] == 'local://assistant'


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
    if _runtime.config.data['server'] or (_runtime.config.data['server_enabled'] and (_runtime.configured_nodes() or _runtime.config.cluster_only)):
        return _runtime.assistants.optimize(request)
    return None


def route_image(prompt, references, **options):
    if _runtime is None or _executing.get() or not _runtime.config.data['server_enabled'] or not (_runtime.configured_nodes() or _runtime.config.cluster_only):
        return None
    from .assistant_settings import load_assistant_settings
    if not load_assistant_settings(_runtime.root / 'config/assistant-settings.json')['enabled']:
        return None
    return _runtime.assistants.optimize_image(prompt, references, options)


def optimization_available():
    if _runtime is None or not _runtime.config.data['server_enabled'] or not (_runtime.configured_nodes() or _runtime.config.cluster_only):
        return None
    from .assistant_settings import load_assistant_settings
    return load_assistant_settings(_runtime.root / 'config/assistant-settings.json')['enabled'] and bool(_runtime.assistants.candidates())


class AssistantBalancer:
    def __init__(self, runtime):
        self.runtime = runtime
        self.lock = threading.Condition()
        self.active = Counter()
        self.turn = 0

    def candidates(self):
        runtime = self.runtime
        infos = {node['base_url']: (node, runtime.node_info(node)) for node in runtime.configured_nodes()}
        candidates = []
        for node, info in infos.values():
            if info.get('assistant_available'):
                # 旧版节点不报告助手类型时按本地模型处理，只会更保守地串行。
                candidates.append({**node, 'info': info, 'local': info.get('assistant_local', True) is not False})
        # 算力节点配置了助手时优先交给节点；无节点助手才使用服务器自己的配置。
        if not candidates and not runtime.config.cluster_only and runtime.local_assistant_info()['enabled']:
            candidates.append({'base_url': '', 'device_name': runtime.config.data['device_name'], 'info': {},
                               'local': uses_local_model(runtime.root)})
        if any(node['local'] for node in candidates):
            reserved = self._reserved_for_queue({base: info for base, (_, info) in infos.items()})
            for node in candidates:
                node['reserved'] = node['base_url'] in reserved
        return candidates

    def _reserved_for_queue(self, known):
        """排队生成任务会按调度顺序分配给空闲节点；这些节点的本地助手不再接新的优化。"""
        runtime = self.runtime
        pending = sum(1 for row in runtime.store.rows('tasks')
                      if row['status'] == 'queued' and not row.get('node') and not row.get('cancel_requested'))
        reserved = set()
        if not pending:
            return reserved
        for node in runtime.execution_nodes():
            info = known.get(node['base_url']) if node['base_url'] else None
            info = info or runtime.node_info(node)
            if info.get('busy') or not info.get('compute_enabled'):
                continue
            reserved.add(node['base_url'])
            if len(reserved) >= pending:
                break
        return reserved

    def _available(self, node):
        if not node['local']:
            return True
        if self.active[node['base_url']] or node.get('reserved'):
            return False
        if node['base_url']:
            return not node['info'].get('busy')
        return not self.runtime.busy()

    def _claim(self, candidates, gated):
        runtime = self.runtime
        with self.lock:
            ready = [node for node in candidates if not gated or self._available(node)]
            if not ready:
                return None
            score = lambda node: self.active[node['base_url']] + node.get('info', {}).get('assistant_running', 0)
            lowest = min(score(node) for node in ready)
            free = [node for node in ready if score(node) == lowest]
            node = free[self.turn % len(free)]
            if not node['base_url']:
                # 与 worker_submit 共用执行锁：检查空闲与登记优化是原子的，生成任务不会在其间接单。
                with runtime.execution_lock:
                    if runtime.config.cluster_only or gated and node['local'] and runtime.busy():
                        return None
                    runtime.assistant_active += 1
            self.turn += 1
            self.active[node['base_url']] += 1
            return node

    @contextmanager
    def reserve(self, wait=0.0, gated=True):
        deadline = time.monotonic() + wait
        while True:
            candidates = self.candidates()
            if not candidates:
                raise ValueError('服务器及算力节点尚未配置可用的 AI 助手')
            node = self._claim(candidates, gated)
            if node:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssistantBusy(BUSY_MESSAGE)
            with self.lock:
                self.lock.wait(min(1.0, remaining))
        try:
            yield node
        finally:
            if not node['base_url']:
                with self.runtime.execution_lock:
                    self.runtime.assistant_active -= 1
            with self.lock:
                self.active[node['base_url']] -= 1
                self.lock.notify_all()

    def _dispatch(self, call, gated=True):
        from fastapi import HTTPException
        deadline = time.monotonic() + WAIT_SECONDS
        while True:
            with self.reserve(max(0.0, deadline - time.monotonic()), gated) as node:
                try:
                    return node, call(node)
                except HTTPException as exc:
                    # 节点在分配后开始生成时拒绝优化（未执行），换节点或稍后重试。
                    if exc.status_code != 409 or not node['base_url']:
                        raise
            if time.monotonic() >= deadline:
                raise AssistantBusy(BUSY_MESSAGE)
            with self.lock:
                self.lock.wait(1.0)

    def optimize(self, request):
        runtime = self.runtime
        server = runtime.config.data['server']
        # 客户端提交的供应商/模型/密钥都不能改变服务器所用的助手。
        request = {key: value for key, value in request.items()
                   if key not in {'providerId', 'baseUrl', 'apiKey', 'encryptedKey', 'model', 'apiType'}}
        if server:
            from fastapi import HTTPException
            try:
                return runtime.rpc(server, '/api/lan/assistant/optimize', request)
            except HTTPException as exc:
                if exc.status_code == 409:
                    raise AssistantBusy(str(exc.detail)) from exc
                raise
        from .assistant_settings import load_assistant_settings
        if not load_assistant_settings(runtime.root / 'config/assistant-settings.json')['enabled']:
            raise ValueError('服务器 AI 助手已关闭')
        request = runtime.resolve_assistant_materials(request)

        def call(node):
            if node['base_url']:
                return runtime.rpc(node, '/api/lan/worker/optimize', request)
            from .prompt_optimizer import optimize_preferred_prompt
            with local_execution():
                return optimize_preferred_prompt(request)
        node, result = self._dispatch(call)
        result.setdefault('optimizer', {}).update(execution_device=node['device_name'],
                                                  execution_node=node['base_url'] or runtime.config.data['device_id'])
        return result

    def optimize_image(self, prompt, references, options):
        # 图片优化在服务器图片任务内执行，服务器自身此时已计为忙碌；保持原并发分配，
        # 本地模型由运行时的 GPU 交接保护，不在此等待以免自锁。
        def call(node):
            if node['base_url']:
                return self.runtime.rpc(node, '/api/lan/worker/optimize-image', {
                    'prompt': prompt, 'references': [base64.b64encode(reference).decode() for reference in references],
                    'options': {**options, 'mask': base64.b64encode(options['mask']).decode() if options.get('mask') else None}})
            from .image_prompt_optimizer import optimize_image_prompt
            with local_execution():
                return optimize_image_prompt(prompt, references, **options)
        node, result = self._dispatch(call, gated=False)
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
