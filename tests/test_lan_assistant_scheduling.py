"""局域网助手调度：本地模型助手不与所在设备的生成争用 GPU，API 助手保持并发。"""
import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.lan_assistant as lan_assistant
import app.prompt_optimizer as prompt_optimizer
from app.lan_assistant import AssistantBalancer, AssistantBusy


def make_runtime(tmp_path, *, local=True, nodes=(), infos=None, tasks=()):
    providers = [{'id': 'local', 'name': '本地', 'baseUrl': 'local://assistant', 'defaultModel': 'qwen', 'enabled': True}] if local else [
        {'id': 'api', 'name': 'API', 'baseUrl': 'http://127.0.0.1:9/v1', 'defaultModel': 'gpt', 'enabled': True}]
    (tmp_path / 'config').mkdir(exist_ok=True)
    (tmp_path / 'config/assistant-providers.json').write_text(json.dumps(providers), encoding='utf-8')
    state = SimpleNamespace(generating=False)
    runtime = SimpleNamespace(
        root=tmp_path, assistant_active=0, execution_lock=threading.RLock(), state=state,
        config=SimpleNamespace(cluster_only=False, data={'server': None, 'server_enabled': True, 'device_name': 'server', 'device_id': 'server-id'}),
        store=SimpleNamespace(rows=lambda table: list(tasks)),
        configured_nodes=lambda: list(nodes),
        local_assistant_info=lambda: {'enabled': True},
        resolve_assistant_materials=lambda request: request,
        rpc=lambda node, path, payload: (infos or {})[node['base_url']]['call'](payload),
    )
    runtime.busy = lambda: bool(runtime.assistant_active) or state.generating
    runtime.info = lambda: {'busy': runtime.busy(), 'compute_enabled': True}
    runtime.node_info = lambda node: runtime.info() if not node['base_url'] else {
        key: value for key, value in infos[node['base_url']].items() if key != 'call'}
    runtime.execution_nodes = lambda: [{'base_url': '', 'device_name': 'server'}, *nodes]
    return runtime


@pytest.fixture
def optimized(monkeypatch):
    calls = []

    def optimize(request):
        calls.append(request['prompt'])
        time.sleep(.2)
        return {'prompt': 'done:' + request['prompt'], 'plan': {}, 'optimizer': {'source': 'assistant'}}

    monkeypatch.setattr(prompt_optimizer, 'optimize_preferred_prompt', optimize)
    monkeypatch.setattr(lan_assistant, 'WAIT_SECONDS', .6)
    return calls


def test_local_assistant_waits_while_own_gpu_generates(tmp_path, optimized):
    runtime = make_runtime(tmp_path)
    runtime.state.generating = True
    with pytest.raises(AssistantBusy):
        AssistantBalancer(runtime).optimize({'prompt': 'second'})
    assert optimized == []
    # 上一条生成完成后同一请求正常优化。
    runtime.state.generating = False
    assert AssistantBalancer(runtime).optimize({'prompt': 'second'})['prompt'] == 'done:second'


def test_generation_finishing_during_wait_resumes_optimization(tmp_path, optimized, monkeypatch):
    monkeypatch.setattr(lan_assistant, 'WAIT_SECONDS', 5)
    runtime = make_runtime(tmp_path)
    runtime.state.generating = True
    threading.Timer(.5, lambda: setattr(runtime.state, 'generating', False)).start()
    started = time.monotonic()
    assert AssistantBalancer(runtime).optimize({'prompt': 'next'})['prompt'] == 'done:next'
    assert time.monotonic() - started >= .5


def test_queued_generation_reserves_idle_device_before_next_optimization(tmp_path, optimized):
    # 上一条已提交但调度器尚未接单：本机 GPU 将先执行它，下一条优化必须等待。
    queued = [{'status': 'queued', 'node': None, 'cancel_requested': False}]
    runtime = make_runtime(tmp_path, tasks=queued)
    with pytest.raises(AssistantBusy):
        AssistantBalancer(runtime).optimize({'prompt': 'second'})
    assert optimized == []


def test_local_optimization_marks_device_busy_for_generation_scheduler(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path)
    seen = []
    monkeypatch.setattr(prompt_optimizer, 'optimize_preferred_prompt',
                        lambda request: seen.append(runtime.busy()) or {'prompt': 'x', 'optimizer': {}})
    AssistantBalancer(runtime).optimize({'prompt': 'one'})
    assert seen == [True] and runtime.assistant_active == 0


def test_local_assistant_runs_one_optimization_at_a_time(tmp_path, optimized, monkeypatch):
    monkeypatch.setattr(lan_assistant, 'WAIT_SECONDS', 5)
    runtime = make_runtime(tmp_path)
    balancer = AssistantBalancer(runtime)
    peak, lock = [0], threading.Lock()
    original = prompt_optimizer.optimize_preferred_prompt

    def tracked(request):
        with lock:
            peak[0] = max(peak[0], runtime.assistant_active)
        return original(request)

    monkeypatch.setattr(prompt_optimizer, 'optimize_preferred_prompt', tracked)
    threads = [threading.Thread(target=balancer.optimize, args=({'prompt': str(index)},)) for index in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert sorted(optimized) == ['0', '1', '2'] and peak[0] == 1


def test_api_assistant_stays_concurrent_while_generating(tmp_path, optimized):
    runtime = make_runtime(tmp_path, local=False, tasks=[{'status': 'queued', 'node': None}])
    runtime.state.generating = True
    balancer = AssistantBalancer(runtime)
    started = time.monotonic()
    threads = [threading.Thread(target=balancer.optimize, args=({'prompt': str(index)},)) for index in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert sorted(optimized) == ['0', '1', '2']
    assert time.monotonic() - started < .55


def test_busy_local_node_is_skipped_and_refusal_moves_to_idle_node(tmp_path, optimized, monkeypatch):
    monkeypatch.setattr(lan_assistant, 'WAIT_SECONDS', 5)
    calls = []

    def refuse(payload):
        # 节点在分配后开始生成：拒绝本次优化，随后状态报告为忙碌。
        calls.append('b')
        infos['http://b']['busy'] = True
        raise HTTPException(409, '生成中')

    infos = {
        'http://b': {'assistant_available': True, 'assistant_local': True, 'busy': False, 'compute_enabled': True, 'call': refuse},
        'http://c': {'assistant_available': True, 'assistant_local': True, 'busy': True, 'compute_enabled': True,
                     'call': lambda payload: calls.append('c') or {'prompt': 'c', 'optimizer': {}}},
    }
    nodes = [{'base_url': base, 'device_name': base[-1]} for base in infos]
    runtime = make_runtime(tmp_path, nodes=nodes, infos=infos)
    balancer = AssistantBalancer(runtime)
    # b 分配后才开始生成并拒绝；c 结束生成后接手，请求不失败。
    threading.Timer(.3, lambda: infos['http://c'].update(busy=False)).start()
    result = balancer.optimize({'prompt': 'p'})
    assert result['optimizer']['execution_device'] == 'c'
    assert calls[0] == 'b' and calls[-1] == 'c'


def test_busy_response_is_retryable_for_clients():
    from app.lan_assistant import busy_response
    response = busy_response(AssistantBusy('忙'))
    assert response.status_code == 409
    assert json.loads(response.body) == {'detail': '忙', 'retry_after': lan_assistant.RETRY_AFTER}
