"""连续对话进程复用、手动预加载与跨进程生成资源交接。"""
import json
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import psutil
import pytest

from app import local_assistant as api, local_assistant_models as models
from app import local_assistant_residency as residency, local_assistant_runtime as runtime


@pytest.fixture
def resident(tmp_path, monkeypatch):
    runtime.close()
    monkeypatch.setattr(runtime, 'OUTPUT_DIR', tmp_path/'outputs')
    monkeypatch.setattr(models, 'ROOT', tmp_path/'models')
    monkeypatch.setattr(models, 'get_model', lambda model: {'id': model, 'path': model+'.gguf'})
    engine = {'path': sys.executable, 'gpu': False}
    monkeypatch.setattr(models, 'ensure_runtime', lambda *_: engine)
    monkeypatch.setattr(runtime, '_server', None)
    monkeypatch.setattr(runtime, '_process', None)
    monkeypatch.setattr(runtime, '_state', {'phase': 'idle', 'message': '本地模型未加载'})
    calls = []

    def llama(row, messages, _max, _temp, _json, logs, _schema, **kwargs):
        command = [sys.executable, '-c', 'import time; time.sleep(300)']
        with runtime._server_process(command, row, engine, 32768, 0, logs, os.environ.copy(), 1234, 'fixture') as (process, _, _, fresh):
            calls.append({'pid': process.pid, 'fresh': fresh, 'messages': messages, **kwargs})
            return '' if kwargs.get('preload') else '完整回复'

    monkeypatch.setattr(runtime, '_llama', llama)
    yield calls
    runtime.close()


def test_continuous_conversation_keeps_pid_and_full_history(resident):
    history = [{'role': 'user', 'content': '第一轮'}]
    assert runtime.complete('fixture', history) == '完整回复'
    first = api.execute({'action': 'status'})
    assert first['phase'] == 'resident' and first['loaded'] and not first['busy']
    history += [{'role': 'assistant', 'content': '完整回复'}, {'role': 'user', 'content': '第二轮'}]
    assert runtime.complete('fixture', history) == '完整回复'
    assert runtime.status()['pid'] == first['pid']
    assert [call['fresh'] for call in resident] == [True, False]
    assert resident[-1]['messages'] == history


def test_manual_load_sends_no_conversation_and_can_unload_and_reload(resident):
    loaded = api.execute({'action': 'load', 'model': 'fixture'})
    assert loaded['loaded'] and resident[-1]['preload'] and resident[-1]['messages'] == []
    pid = loaded['pid']
    assert runtime.complete('fixture', [{'role': 'user', 'content': '你好'}]) == '完整回复'
    assert resident[-1]['fresh'] is False
    runtime.close()
    assert not runtime.status()['loaded'] and not psutil.pid_exists(pid)
    assert api.execute({'action': 'load', 'model': 'fixture'})['pid'] != pid


def test_ai_set_continuous_chat_reuses_resident_model(resident, monkeypatch):
    from app.ai_set_assistant import StageAssistant
    assistant = StageAssistant(Path.cwd())
    monkeypatch.setattr(assistant, 'configured', lambda _: [
        {'id': 'local', 'defaultModel': 'fixture', 'baseUrl': 'local://assistant'}])
    packet = {'provider': 'local', 'model': 'fixture', 'messages': [],
              'system_prompt': '你是片场助手', 'message': '设计第一个镜头'}
    first = asyncio.run(assistant.complete('workbench', packet, lambda *_: None))
    pid = runtime.status()['pid']
    packet['messages'] = [{'role': 'user', 'content': packet['message']},
                          {'role': 'assistant', 'content': first['text']}]
    packet['message'] = '继续设计第二个镜头'
    second = asyncio.run(assistant.complete('workbench', packet, lambda *_: None))
    assert second['text'] == '完整回复' and runtime.status()['pid'] == pid
    assert resident[-1]['fresh'] is False
    assert resident[-1]['messages'][1:3] == packet['messages']


@pytest.mark.parametrize('kind', ['image', 'video'])
def test_generation_from_another_service_unloads_before_gpu_slot(resident, kind):
    pid = runtime.load('fixture')['pid']
    script = '''
import sys
from pathlib import Path
import psutil
from app.gpu_scheduler import image_gpu_slot, video_gpu_slot
slot = image_gpu_slot if sys.argv[3] == 'image' else video_gpu_slot
with slot(Path(sys.argv[1]), timeout=5):
    assert not psutil.pid_exists(int(sys.argv[2]))
'''
    subprocess.run([sys.executable, '-c', script, str(runtime.OUTPUT_DIR), str(pid), kind],
                   check=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    # 无需设置页先轮询状态，对话入口本身也能在资源交接后重新加载。
    assert runtime.load('fixture')['loaded']
    assert resident[-1]['pid'] != pid and resident[-1]['fresh']


def test_switching_model_releases_previous_process(resident):
    pid = runtime.load('fixture')['pid']
    replacement = runtime.load('other')
    assert replacement['pid'] != pid and not psutil.pid_exists(pid)


def test_cross_process_generation_cancels_active_inference(resident, monkeypatch):
    entered = threading.Event()
    failures = []
    normal = runtime._llama

    def active(*args, **kwargs):
        normal(*args, **kwargs)
        entered.set()
        runtime._server['process'].wait(timeout=5)
        runtime._check_release()

    def chat():
        try:
            runtime.complete('fixture', [{'role': 'user', 'content': '长回复'}])
        except RuntimeError as error:
            failures.append(str(error))

    monkeypatch.setattr(runtime, '_llama', active)
    thread = threading.Thread(target=chat)
    thread.start()
    try:
        assert entered.wait(3)
        script = 'from pathlib import Path; from app.gpu_scheduler import video_gpu_slot; import sys;\nwith video_gpu_slot(Path(sys.argv[1]),timeout=5): pass'
        subprocess.run([sys.executable, '-c', script, str(runtime.OUTPUT_DIR)], check=True, timeout=10,
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    finally:
        thread.join(5)
    assert failures and '卸载' in failures[0]
    assert not runtime.status()['loaded']


def test_generation_waits_for_protected_prompt_optimization(resident, monkeypatch, tmp_path):
    """生成提示词优化已占用 GPU 时，其他服务的视频任务等待其完成，不中止优化。"""
    entered = threading.Event()
    finished = {}
    results, failures = [], []
    normal = runtime._llama

    def active(*args, **kwargs):
        normal(*args, **kwargs)
        entered.set()
        for _ in range(15):
            runtime._check_release()
            time.sleep(.1)
        finished['at'] = time.time()
        return '优化完成'

    def optimize():
        try:
            results.append(runtime.complete('fixture', [{'role': 'user', 'content': '镜头'}], preemptible=False))
        except RuntimeError as error:
            failures.append(str(error))

    monkeypatch.setattr(runtime, '_llama', active)
    thread = threading.Thread(target=optimize)
    thread.start()
    marker = tmp_path / 'video-entered.txt'
    try:
        assert entered.wait(3)
        pid = runtime._server['process'].pid
        script = ('import sys, time; from pathlib import Path; from app.gpu_scheduler import video_gpu_slot\n'
                  'with video_gpu_slot(Path(sys.argv[1]), timeout=10): Path(sys.argv[2]).write_text(str(time.time()))')
        subprocess.run([sys.executable, '-c', script, str(runtime.OUTPUT_DIR), str(marker)], check=True, timeout=20,
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    finally:
        thread.join(5)
    assert not failures and results == ['优化完成']
    # 视频在优化返回后才取得 GPU，并在进入前卸载常驻助手。
    assert float(marker.read_text()) >= finished['at']
    assert not psutil.pid_exists(pid)


def test_waiting_prompt_optimization_yields_vram_without_cancelling(resident):
    """优化等待 GPU 期间先释放常驻进程；生成交接不取消，GPU 空闲后重新加载完成。"""
    from app.process_lock import InterProcessLock
    old = runtime.load('fixture')['pid']
    results, failures = [], []

    def optimize():
        try:
            results.append(runtime.complete('fixture', [{'role': 'user', 'content': '镜头'}], preemptible=False))
        except RuntimeError as error:
            failures.append(str(error))

    lock = InterProcessLock(runtime.OUTPUT_DIR / 'runtime/clone-gpu.lock', 5)
    with lock:
        thread = threading.Thread(target=optimize)
        thread.start()
        deadline = time.monotonic() + 5
        while psutil.pid_exists(old) and time.monotonic() < deadline:
            time.sleep(.05)
        assert not psutil.pid_exists(old)
        assert residency.release_for_generation(runtime.OUTPUT_DIR) is False
        assert thread.is_alive()
    thread.join(5)
    assert not failures and results == ['完整回复']
    assert resident[-1]['fresh'] and resident[-1]['pid'] != old


def test_chat_is_still_cancelled_by_generation_handoff(resident, monkeypatch):
    """普通对话保持原行为：生成任务交接时中止。"""
    entered = threading.Event()
    failures = []
    normal = runtime._llama

    def active(*args, **kwargs):
        normal(*args, **kwargs)
        entered.set()
        for _ in range(50):
            runtime._check_release()
            time.sleep(.1)
        return '不应返回'

    def chat():
        try:
            runtime.complete('fixture', [{'role': 'user', 'content': '长回复'}])
        except RuntimeError as error:
            failures.append(str(error))

    monkeypatch.setattr(runtime, '_llama', active)
    thread = threading.Thread(target=chat)
    thread.start()
    assert entered.wait(3)
    residency.release_for_generation(runtime.OUTPUT_DIR)
    thread.join(5)
    assert failures and '卸载' in failures[0]


def test_unload_during_model_startup_cancels_before_generation(resident, monkeypatch):
    entered, resume = threading.Event(), threading.Event()
    failures = []

    def prepare(check, _progress):
        entered.set()
        assert resume.wait(3)
        check()
        return {'gpu': False}

    def load():
        try:
            runtime.load('fixture')
        except RuntimeError as error:
            failures.append(str(error))

    monkeypatch.setattr(models, 'ensure_runtime', prepare)
    thread = threading.Thread(target=load)
    thread.start()
    try:
        assert entered.wait(3)
        residency.release(runtime.OUTPUT_DIR)
    finally:
        resume.set()
        thread.join(3)
    assert failures and '卸载' in failures[0]
    assert not resident and not runtime.status()['loaded']


def test_handoff_does_not_terminate_reused_pid(resident):
    path = residency._path(runtime.OUTPUT_DIR)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'pid': os.getpid(), 'created': psutil.Process().create_time()-1, 'owner': -1}))
    assert not residency.release(runtime.OUTPUT_DIR)
    assert psutil.Process().is_running()
