"""本项目助手推理进程的跨服务资源交接。"""
import json
import os
import sys

import psutil


def _path(directory):
    return directory / 'runtime/assistant-model-resident.json'


def _read_record(path):
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
        process = psutil.Process(record['pid'])
        if process.create_time() == record['created'] and process.is_running():
            return record
    except (FileNotFoundError, psutil.NoSuchProcess):
        pass
    return None


def read(directory):
    return _read_record(_path(directory))


def release_for_generation(directory):
    record = _read_record(directory / 'runtime/video-studio-analysis-resident.json')
    if record:
        try:
            process = psutil.Process(record['pid'])
            if process.create_time() == record['created']:
                process.terminate()
                process.wait(timeout=8)
        except psutil.NoSuchProcess:
            pass
    return _release(directory, generation=True)


def register(directory, process, state):
    from .gpu_scheduler import _write
    _write(_path(directory), {**state, 'pid': process.pid,
                             'created': psutil.Process(process.pid).create_time(), 'owner': os.getpid()})


def forget(directory, pid):
    try:
        path = _path(directory)
        if json.loads(path.read_text(encoding='utf-8'))['pid'] == pid:
            path.unlink(missing_ok=True)
    except FileNotFoundError:
        pass


def release_requested(directory, pid):
    try:
        record = json.loads(_path(directory).read_text(encoding='utf-8'))
        return record['pid'] == pid and record.get('release_requested', False)
    except FileNotFoundError:
        return False


def release(directory):
    """仅卸载登记且创建时间匹配的助手，等待进程退出才交出 GPU。"""
    return _release(directory)


def _release(directory, *, generation=False):
    """generation=True 表示生成任务交接：正在进行的生成提示词优化不取消，
    已持有 GPU 的让其完成（生成任务在 GPU 锁上等待），未持有的先释放显存。
    """
    runtime = sys.modules.get('app.local_assistant_runtime')
    local = runtime is not None and runtime.OUTPUT_DIR == directory
    if generation and local:
        yielded = runtime.yield_for_generation()
        if yielded is not None:
            return yielded
    record = read(directory)
    if not record:
        if local and runtime._lock.locked():
            runtime.close()
        return False
    if generation and record['owner'] != os.getpid() and record.get('busy') and record.get('protected'):
        return False
    from .gpu_scheduler import _write
    _write(_path(directory), {**record, 'release_requested': True})
    if record['owner'] == os.getpid():
        from .local_assistant_runtime import close
        close()
    try:
        process = psutil.Process(record['pid'])
        if process.create_time() == record['created']:
            process.terminate()
            process.wait(timeout=8)
    except psutil.NoSuchProcess:
        pass
    return True
