"""本地 GGUF 助手；连续对话常驻，生成任务接管时释放。"""
from contextlib import contextmanager, ExitStack
from functools import lru_cache
import atexit
import ctypes
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import threading
import time
import httpx
import psutil
from . import local_assistant_models, local_assistant_residency as residency
from .config import ROOT_DIR, OUTPUT_DIR

TIMEOUT = 900
CONTEXT = 32768
MAX_CONTEXT = 131072
MAX_LOAD_ATTEMPTS = 6
_lock = threading.Lock()
_state_lock = threading.RLock()
_release_requested = threading.Event()
_process = None
_server = None
# 生成提示词优化是下一次提交的前置步骤，生成交接不得取消；由 _state_lock 保护。
_protected = False
_holding_gpu = False
_state = {"phase": "idle", "message": "本地模型未加载，对话时自动加载"}

class AnalysisContextExceeded(RuntimeError):
    pass

class PlannerOutputTruncated(RuntimeError):
    pass

def settings():
    path = ROOT_DIR / "config/local-assistant.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        saved = {}
    context = saved.get("context_tokens", 0)
    if type(context) is not int or context != 0 and not 4096 <= context <= MAX_CONTEXT:
        raise ValueError("上下文长度须为 0（自动）或 4096–131072")
    return {"context_tokens": context}

def save_settings(value):
    context = value.get("context_tokens")
    if type(context) is not int or context != 0 and not 4096 <= context <= MAX_CONTEXT:
        raise ValueError("上下文长度须为 0（自动）或 4096–131072")
    from .external_models import atomic_json
    atomic_json(ROOT_DIR / "config/local-assistant.json", {"context_tokens": context})
    return settings()

def status():
    if _server and _server['process'].poll() is not None and _lock.acquire(blocking=False):
        try:
            _dispose_server()
            with _state_lock:
                _state.update(phase='idle', message='本地模型已卸载')
        finally:
            _lock.release()
    with _state_lock:
        current = {**_state, "busy": _lock.locked(), "pid": _process.pid if _process and _process.poll() is None else None}
    if not current['busy'] and not current['pid']:
        shared = residency.read(OUTPUT_DIR)
        if shared:
            return {**shared, 'loaded': True}
    return {**current, 'loaded': bool(current['pid'])}

def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

def _check_release():
    if _release_requested.is_set():
        raise RuntimeError("本地助手已卸载并让出资源，本次推理已停止；对话和原始提示词保留")
    server = _server  # 生成交接可能在其他线程清空 _server
    if server and residency.release_requested(OUTPUT_DIR, server['process'].pid):
        # 等待 GPU 的提示词优化只交出旧进程，取得 GPU 后重新加载，不中止本次优化。
        if _protected and not _holding_gpu:
            return
        raise RuntimeError("本地助手已卸载并让出资源，本次推理已停止；对话和原始提示词保留")


def yield_for_generation():
    """生成任务请求 GPU 时调用。仅处理正在进行的提示词优化，其余情况返回 None 由调用方卸载。

    已持有 GPU 锁的优化继续完成，生成任务在 GPU 锁上等待；尚未取得 GPU 的优化先释放旧进程显存，
    取得 GPU 后重新加载，本次请求不取消。
    """
    with _state_lock:
        if not (_protected and _lock.locked()):
            return None
        if _holding_gpu:
            return False
        if not _server:
            return False
        _dispose_server()
        _state.update(phase='waiting', message='已为生成任务让出显存，GPU 空闲后继续优化提示词')
        return True

def _dispose_server():
    global _server
    if _server:
        pid = _server['process'].pid
        _server["stack"].close()
        if _server["process"].poll() is None or not getattr(_server["process"], "_h3_exit_confirmed", True):
            raise RuntimeError("本地助手进程尚未确认退出，未释放 GPU 锁")
        _server = None
        residency.forget(OUTPUT_DIR, pid)

def close():
    _release_requested.set()
    with _state_lock:
        if _process and _process.poll() is None:
            _process.terminate()
    if _lock.acquire(blocking=False):
        try:
            _dispose_server()
            with _state_lock:
                _state.update(phase='idle', message='本地模型已卸载，资源已释放')
        finally:
            _lock.release()
    return status()

@contextmanager
def idle_model_files():
    if not _lock.acquire(blocking=False):
        raise ValueError("本地助手正在优化，不能删除模型副本")
    try:
        _dispose_server()
        yield
    finally:
        _lock.release()

@contextmanager
def owned_process(command, *, analysis=False, **kwargs):
    """Windows Job 在宿主意外退出时回收子进程；正常退出也只结束本次子进程。"""
    # 冻结桌面后端的 stdin 由退出监听线程持续读取，不能让计算子进程继承该管道。
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
        creationflags=(subprocess.CREATE_NO_WINDOW | 0x4) if os.name == "nt" else 0, **kwargs)
    job = None
    try:
        if os.name == "nt" and process.poll() is None:
            from ctypes import wintypes
            class Limits(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]
            class IO(ctypes.Structure):
                _fields_ = [(key, ctypes.c_uint64) for key in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]
            class Extended(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", Limits), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateJobObjectW.restype = wintypes.HANDLE
            kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
            job = kernel.CreateJobObjectW(None, None)
            info = Extended()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) or (not kernel.AssignProcessToJobObject(job, wintypes.HANDLE(int(process._handle))) and process.poll() is None):
                raise OSError("无法建立本地优化进程退出保护")
            # 先加入Job再运行，避免Python启动器在归属建立前产生逃逸子进程。
            psutil.Process(process.pid).resume()
        if analysis:
            global _process
            with _state_lock:
                _process = process
            _check_release()
        yield process
    finally:
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=8)
        finally:
            if job:
                # Windows venv 启动器可能先退出，Job 内的真实计算子进程仍在收尾。
                # 等整个受管进程树退出，才能释放日志句柄与机器租约。
                process._h3_exit_confirmed = False
                kernel.TerminateJobObject(job, 1)
                accounting = (ctypes.c_uint32 * 12)()
                deadline = time.monotonic() + 8
                try:
                    while True:
                        if not kernel.QueryInformationJobObject(job, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None):
                            raise OSError("无法确认优化进程树退出，保留资源租约")
                        if accounting[10] == 0:  # ActiveProcesses
                            process._h3_exit_confirmed = True
                            break
                        if time.monotonic() >= deadline:
                            raise RuntimeError("优化进程树尚未全部退出，保留资源租约")
                        time.sleep(.05)
                finally:
                    kernel.CloseHandle(job)
            if analysis and process.poll() is not None and getattr(process, "_h3_exit_confirmed", True):
                with _state_lock:
                    _state.update(last_pid=process.pid, last_exit_code=process.returncode)
                    if _process is process:
                        _process = None


def _messages(messages):
    if not isinstance(messages, list) or not messages or len(messages) > 200:
        raise ValueError("本地助手需要 1–200 条有效消息")
    result = []
    for message in messages:
        if not isinstance(message, dict):
            raise ValueError("本地助手消息格式无效")
        content = message.get("content", "")
        if message.get("role") not in {"system", "user", "assistant"}:
            raise ValueError("本地优化消息格式无效")
        if isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    raise ValueError("本地优化消息格式无效")
                if part.get("type") == "text" and isinstance(part.get("text"), str):
                    continue
                if (part.get("type") == "image_url" and isinstance(part.get("image_url"), dict)
                        and isinstance(part["image_url"].get("url"), str) and part["image_url"]["url"]):
                    continue
                raise ValueError("本地优化仅支持文本和图片消息，不支持当前输入类型")
            if all(part["type"] == "text" for part in content):
                content = "\n".join(part["text"] for part in content)
        elif not isinstance(content, str):
            raise ValueError("本地优化消息格式无效")
        result.append({"role": message["role"], "content": content})
    return result


def _has_images(messages):
    return any(isinstance(message["content"], list) and any(part["type"] == "image_url" for part in message["content"])
               for message in messages)


class _ContextTooSmall(RuntimeError):
    def __init__(self, required):
        self.required = required


class _ModelMemoryError(RuntimeError):
    pass


def _memory_error(text):
    return any(marker in text.lower() for marker in (
        "out of memory", "cudamalloc failed", "failed to allocate", "cannot allocate memory",
        "erroroutofdevicememory", "erroroutofhostmemory", "vk_error_out_of_device_memory"))


def _confirmed_gpu_layers(text):
    pairs = re.findall(r"\boffloaded\s+(\d+)\s*/\s*(\d+)\s+layers\s+to\s+GPU\b", text, re.I)
    if not pairs:
        return 0
    actual, total = map(int, pairs[-1])
    return actual if actual == total and actual > 0 else 0


def _failure_log(path, start):
    with path.open("rb") as log:
        log.seek(max(start, path.stat().st_size - 16000))
        return log.read().decode("utf-8", errors="replace")


def _context_required(response):
    # 只提取数字，不能把包含用户提示词或内部令牌的服务端错误直接展示出去。
    try:
        body = response.json()
        error = body.get("error", body)
        if isinstance(error, dict):
            count = error.get("n_prompt_tokens")
            if isinstance(count, int) and count > 0:
                return count
            message = str(error.get("message", ""))
        else:
            message = str(error)
    except (ValueError, AttributeError):
        message = response.text
    match = re.search(r"request\s*\((\d+)\s*tokens\)\s*exceeds", message, re.I)
    return int(match[1]) if match else None


def _prompt_tokens(client, endpoint, headers, payload):
    """使用同一推理组件的聊天模板和分词器；旧组件不支持时由完成接口校验。"""
    if _has_images(payload["messages"]):
        # 普通 /tokenize 不计算视觉编码后的 token，由多模态完成接口准确校验。
        return None
    response = client.post(endpoint + "/apply-template", headers=headers, json={
        "messages": payload["messages"], "chat_template_kwargs": payload["chat_template_kwargs"]})
    if response.status_code != 200:
        return None
    prompt = response.json().get("prompt")
    if not isinstance(prompt, str):
        return None
    response = client.post(endpoint + "/tokenize", headers=headers,
        json={"content": prompt, "add_special": False, "parse_special": True})
    if response.status_code == 200:
        tokens = response.json().get("tokens")
        if isinstance(tokens, list):
            return len(tokens)
    return None


@lru_cache(maxsize=8)
def _content_only_options(path, modified, libraries):
    """按组件实际支持的开关将思考预算归零；保留聊天优化以执行JSON约束。"""
    env = {**os.environ, 'PATH': os.pathsep.join([*libraries, os.environ.get('PATH', '')])}
    try:
        result = subprocess.run([path, '--help'], cwd=str(Path(path).parent), env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
            timeout=10, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    except (OSError, subprocess.SubprocessError):
        return ()
    options = []
    if '--reasoning-budget ' in result.stdout:
        options.extend(['--reasoning-budget', '0'])
    return tuple(options)


@contextmanager
def _server_process(command, row, runtime, context, gpu_layers, directory, env, port, token):
    global _server
    key = (row["id"], row["path"], runtime["path"], context, gpu_layers, row.get("mmproj"), runtime.get("device"))
    if _server and (_server["key"] != key or _server["process"].poll() is not None):
        _dispose_server()
    fresh = _server is None
    if fresh:
        stack = ExitStack()
        try:
            log = stack.enter_context((directory / "inference.log").open("ab", buffering=0))
            process = stack.enter_context(owned_process(command, analysis=True,
                cwd=str(Path(runtime["path"]).parent), env=env, stdout=log, stderr=log))
            _server = {"key": key, "process": process, "stack": stack, "port": port, "token": token}
        except BaseException:
            stack.close()
            raise
    try:
        residency.register(OUTPUT_DIR, _server['process'], {**_state, 'model_id': row['id'], 'busy': True, 'protected': _protected})
        yield _server["process"], f"http://127.0.0.1:{_server['port']}", _server["token"], fresh
    except BaseException:
        _dispose_server()
        raise


def _llama_attempt(row, messages, max_tokens, temperature, json_mode, directory, response_schema,
                   runtime, context, gpu_layers, fixed_context=False, native_schema=False, preload=False):
    port = free_port()
    token = secrets.token_urlsafe(32)
    command = [runtime["path"], "-m", row["path"], "--host", "127.0.0.1", "--port", str(port),
        "--alias", row["id"], "--api-key", token, "-c", str(context), "--parallel", "1",
        "--threads", str(min(8, os.cpu_count() or 4)), "-ngl", str(gpu_layers), "--no-warmup"]
    if runtime.get("require_gpu"):
        # 此版本把 ggml 模型加载信息记录在级别 4，默认级别 3 不输出卸载证明。
        command.extend(["--device", runtime["device"], "--fit", "off", "--log-verbosity", "4"])
    if row.get("mmproj"):
        command.extend(["--mmproj", row["mmproj"]])
        if gpu_layers == 0:
            command.append("--no-mmproj-offload")
    if os.name != 'nt':
        from .linux_assistant import runtime_options
        command.extend(runtime_options(ROOT_DIR, row['path'], local_assistant_models.gguf_info))
    env = {**os.environ, "LLAMA_ARG_REASONING": "off",
           "PATH": os.pathsep.join([*runtime.get("library_paths", []), os.environ.get("PATH", "")])}
    command.extend(_content_only_options(runtime['path'], Path(runtime['path']).stat().st_mtime_ns,
                                        tuple(runtime.get('library_paths', []))))
    _check_release()
    log_path = directory / "inference.log"
    log_start = log_path.stat().st_size if log_path.exists() else 0
    with _server_process(command, row, runtime, context, gpu_layers, directory, env, port, token) as (process, endpoint, token, fresh):
        deadline = time.monotonic() + 180
        with httpx.Client(timeout=2, trust_env=False) as client:
            while fresh and time.monotonic() < deadline:
                _check_release()
                if process.poll() is not None:
                    if _memory_error(_failure_log(log_path, log_start)):
                        raise _ModelMemoryError()
                    raise RuntimeError("本地模型启动失败，请检查模型及可用内存；详情见优化运行日志")
                try:
                    if client.get(endpoint + "/health").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.25)
            if fresh and time.monotonic() >= deadline:
                raise RuntimeError("本地模型加载超时，请检查可用内存")
        if runtime.get("require_gpu") and fresh:
            with log_path.open("rb") as log:
                log.seek(log_start)
                offloaded = _confirmed_gpu_layers(log.read(1024 * 1024).decode("utf-8", errors="replace"))
            if not offloaded:
                raise RuntimeError("本地推理组件未确认模型全层加载到 RTX 显卡，已中止推理；详情见优化运行日志")
            with _state_lock:
                _state.update(offloaded_layers=offloaded, device_name=runtime["device_name"])
        _check_release()
        if preload:
            return ''
        payload = {"model": row["id"], "messages": messages, "temperature": temperature, "max_tokens": max_tokens,
                   "chat_template_kwargs": {"enable_thinking": False}, "stream": False}
        if json_mode:
            payload["response_format"] = {"type": "json_object", "schema": response_schema or {"type": "object"}}
        headers = {"Authorization": "Bearer " + token}
        with httpx.Client(timeout=60, trust_env=False) as client:
            count = _prompt_tokens(client, endpoint, headers, payload)
        _check_release()
        if count is not None:
            with _state_lock:
                _state["prompt_tokens"] = count
            if count + max_tokens + 256 > context:
                raise _ContextTooSmall(count + max_tokens + 256)
        with _state_lock:
            _check_release()
            message = "正在本机推理，完成后保留模型供连续对话使用"
            if runtime.get("require_gpu"):
                message = f"{runtime['device_name']} 正在推理 · 已加载 {_state['offloaded_layers']} 层"
            _state.update(phase="analysing", message=message)
        with httpx.Client(timeout=TIMEOUT, trust_env=False) as client:
            response = client.post(endpoint + "/v1/chat/completions", headers=headers, json=payload)
        _check_release()
        if response.status_code >= 400:
            count = _context_required(response) if response.status_code == 400 else None
            if count:
                raise _ContextTooSmall(count + max_tokens + 256)
            if _memory_error(response.text):
                raise _ModelMemoryError()
            raise RuntimeError(f"本地模型请求失败（HTTP {response.status_code}），请检查推理组件与请求格式；详情见优化运行日志")
        body = response.json()
        choice = (body.get("choices") or [{}])[0]
        if choice.get("finish_reason") == "length":
            count = (body.get("usage") or {}).get("prompt_tokens")
            if isinstance(count, int) and count > 0 and count + max_tokens + 256 > context:
                with _state_lock:
                    _state["prompt_tokens"] = count
                # 多模态输入只能由推理服务准确计数。输入虽能放下，但服务可能
                # 静默压缩输出到剩余上下文；确认旧进程退出后再扩容并完整重试。
                raise _ContextTooSmall(count + max_tokens + 256)
            raise PlannerOutputTruncated("本地模型输出达到上限，请缩小优化批次")
        if choice.get("finish_reason") != "stop":
            raise RuntimeError("本地模型未返回完整优化结果")
        return choice.get("message", {}).get("content", "")


def _llama(row, messages, max_tokens, temperature, json_mode, directory, response_schema=None, native_schema=False, preload=False):
    configured = settings()["context_tokens"]
    runtime = local_assistant_models.runtime()
    if not runtime:
        raise ValueError("本地推理组件不可用，请在优化模型管理中下载")
    info = local_assistant_models.gguf_info(Path(row["path"]))
    trained = [value for key, value in info.items() if key.endswith(".context_length") and isinstance(value, int) and value > 0]
    limit = min(MAX_CONTEXT, min(trained)) if trained else MAX_CONTEXT
    if configured:
        limit = min(limit, configured)
    context = limit if configured else min(CONTEXT, limit)
    require_gpu = runtime.get("require_gpu", False)
    layers = [999] if require_gpu else [99, 16, 0] if runtime["gpu"] else [0]
    layer_index = 0
    if (_server and _server["key"][:3] == (row["id"], row["path"], runtime["path"])
            and _server["key"][4] in layers and _server["key"][6] == runtime.get("device")):
        if not row.get("mmproj") and _server["key"][5]:
            # 图片观察后的纯文本修补仍可使用同一视觉服务，避免来回重载权重。
            row = {**row, "mmproj": _server["key"][5]}
        if not configured and _server["key"][3] <= limit:
            context = _server["key"][3]
        layer_index = layers.index(_server["key"][4])
    smallest_context = min(limit, max(4096, ((max_tokens + 256 + 511) // 512) * 512))
    memory_ceiling = limit + 1
    memory_message = "RTX 显存不足以全层加载所选模型，请选择较小的 4B / Q4 模型或分批优化"
    for attempt in range(1, MAX_LOAD_ATTEMPTS + 1):
        _check_release()
        # 前一轮必须退出后才允许重新加载；退出失败不得叠加第二份权重。
        with _state_lock:
            if _process and _process.poll() is None and not _server:
                raise RuntimeError("优化模型尚未确认退出，未重新加载")
            _state.update(phase="loading", context_tokens=context, gpu_layers=layers[layer_index],
                          configured_context_tokens=configured,
                          load_attempt=attempt, message="正在按需加载优化模型" if attempt == 1 else "旧模型已释放，正在自动调整资源并重新加载")
        log_path = directory / "inference.log"
        log_start = log_path.stat().st_size if log_path.exists() else 0
        with log_path.open("ab") as log:
            log.write(f"\n[analysis] attempt={attempt} context={context} gpu_layers={layers[layer_index]}\n".encode())
        try:
            return _llama_attempt(row, messages, max_tokens, temperature, json_mode, directory,
                response_schema, runtime, context, layers[layer_index], fixed_context=bool(configured),
                **({'native_schema': True} if native_schema else {}), **({'preload': True} if preload else {}))
        except _ContextTooSmall as exc:
            _check_release()
            if configured or exc.required > limit or exc.required <= context:
                reason = f"设置的上下文长度为{configured}，结合模型上限本次可用{limit}" if configured else f"当前模型安全上限为 {limit}"
                raise AnalysisContextExceeded(f"本地优化需要至少 {exc.required} tokens，{reason}；请在设置中调整上下文长度或按场次分批优化") from None
            unit = 512 if require_gpu else 4096
            smallest = min(limit, ((exc.required + unit - 1) // unit) * unit)
            if require_gpu and smallest >= memory_ceiling:
                raise RuntimeError(memory_message) from None
            smallest_context = max(smallest, smallest_context)
            context = smallest
        except (_ModelMemoryError, httpx.TransportError) as exc:
            _check_release()
            if isinstance(exc, httpx.TransportError) and not _memory_error(_failure_log(log_path, log_start)):
                raise
            if require_gpu:
                if configured or context <= smallest_context:
                    raise RuntimeError(memory_message) from None
                memory_ceiling = min(memory_ceiling, context)
                context = max(smallest_context, (context // 1024) * 512)
                continue
            if layer_index + 1 >= len(layers):
                raise RuntimeError("本地模型已尝试降低显存占用并使用 CPU，系统可用内存仍不足；模型进程已释放，请选择较小模型或分批优化") from None
            layer_index += 1
    raise RuntimeError("本地模型自动调整已达次数上限，已停止加载并释放资源；请分批优化或选择较小模型")


def complete(model_id, messages, *, max_tokens=8192, temperature=0, json_mode=False, response_schema=None,
             preemptible=True):
    """preemptible=False 用于生成提示词优化：生成任务交接时等待其完成，而不是中止。"""
    messages = _messages(messages)
    if not messages:
        raise ValueError("请填写优化消息")
    if type(max_tokens) is not int or not 128 <= max_tokens <= 16384:
        raise ValueError("本地助手输出上限须为 128–16384 tokens")
    return _run(model_id, messages, max_tokens, temperature, json_mode, response_schema, preemptible=preemptible)


def load(model_id):
    _run(model_id, [], 8192, 0, False, None, preload=True)
    return status()


@contextmanager
def _gpu_lock(path):
    """受保护的优化在等待生成任务期间不占显存：拿不到锁时先释放常驻进程再等待。"""
    from .process_lock import InterProcessLock
    global _holding_gpu
    lock = None
    if _protected:
        try:
            lock = InterProcessLock(path, 0, _check_release).__enter__()
        except TimeoutError:
            with _state_lock:
                if _server:
                    _dispose_server()
                _state.update(phase="waiting", message="正在等待生成任务释放 GPU，完成后继续优化提示词")
    if lock is None:
        lock = InterProcessLock(path, 1800, _check_release).__enter__()
    try:
        with _state_lock:
            _holding_gpu = True
            if _server and (_server['process'].poll() is not None
                            or residency.release_requested(OUTPUT_DIR, _server['process'].pid)):
                # 等锁期间被其他服务交接的旧进程，取得 GPU 后清理并重新加载。
                _dispose_server()
            if _protected and _server:
                residency.register(OUTPUT_DIR, _server['process'], {**_state, 'busy': True, 'protected': True})
        yield
    finally:
        with _state_lock:
            _holding_gpu = False
        lock.__exit__(None, None, None)


def _run(model_id, messages, max_tokens, temperature, json_mode, response_schema, preload=False, preemptible=True):
    global _protected
    with _lock:
        with _state_lock:
            _protected = not preemptible and not preload
        try:
            return _run_locked(model_id, messages, max_tokens, temperature, json_mode, response_schema, preload)
        finally:
            with _state_lock:
                _protected = False


def _run_locked(model_id, messages, max_tokens, temperature, json_mode, response_schema, preload):
    global _holding_gpu
    with _state_lock:
        if _server and _server['process'].poll() is not None:
            _dispose_server()
    row = local_assistant_models.get_model(model_id)
    if _has_images(messages) or preload and (row.get('supports_vision') or local_assistant_models.ASSETS.get(model_id, {}).get('dependencies')):
        row = {**row, "mmproj": local_assistant_models.vision_projector(row)}
    _release_requested.clear()
    with _state_lock:
        _state.update(phase="waiting", model=row.get("name", model_id), model_id=model_id, prompt_tokens=None,
                      message="正在等待本机计算资源")
        if not (_server and _server['process'].poll() is None):
            _state.update(context_tokens=None, gpu_layers=None, offloaded_layers=None, device_name=None)
    def download_progress(received):
        with _state_lock:
            _state.update(phase="preparing", message=f"正在自动补齐 RTX GPU 推理组件 · {received / 1024**2:.1f} MiB")

    try:
        engine = local_assistant_models.ensure_runtime(_check_release, download_progress)
        if not engine:
            raise ValueError("本地推理组件不可用，请在优化模型管理中下载")
    except Exception:
        with _state_lock:
            _state.update(phase="idle", message="本地模型未加载")
        raise
    from .gpu_scheduler import release_local_models_for_auxiliary, _release_standalone_image_models
    from .comfy_client import ComfyClient
    logs = local_assistant_models.ROOT / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    # GPU 锁覆盖加载、扩容、生成及退出确认。不会启动或结束其他软件进程。
    with _gpu_lock(OUTPUT_DIR / "runtime/clone-gpu.lock"):
        _check_release()
        shared = residency.read(OUTPUT_DIR)
        if shared and shared['owner'] != os.getpid():
            residency.release(OUTPUT_DIR)
        if engine.get("gpu") and not (_server and _server['process'].poll() is None):
            _release_standalone_image_models(OUTPUT_DIR)
            client = ComfyClient()
            try:
                release_local_models_for_auxiliary(OUTPUT_DIR, client)
            finally:
                client._startup_executor.shutdown(wait=False)
        try:
            result = _llama(row, messages, max_tokens, temperature, json_mode, logs, response_schema,
                            **({'preload': True} if preload else {}))
            if not preload and (not isinstance(result, str) or not result.strip()):
                raise RuntimeError("本地助手返回了空内容")
            _check_release()
            with _state_lock:
                # 结果已完整返回；此后生成任务可立即卸载常驻模型。
                _holding_gpu = False
                _state.update(phase='resident', message='本地模型已加载，连续对话保持常驻；生成任务提交时自动卸载')
                if _server and _server['process'].poll() is None:
                    residency.register(OUTPUT_DIR, _server['process'], {**_state, 'busy': False})
            return result.strip()
        except BaseException:
            _dispose_server()
            with _state_lock:
                _state.update(phase="idle", message="本地模型已卸载，资源已释放")
            raise

atexit.register(close)
