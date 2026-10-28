"""核验系统 Python 服务归属；安装前可显式停止目标目录的旧后台。"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import psutil


def _normalized(path):
    return os.path.normcase(os.path.realpath(path))


def _entrypoint(arguments):
    """解析解释器入口，避免把 -c 脚本的参数误当成 -m 服务。"""
    index = 1
    while index < len(arguments):
        argument = arguments[index]
        if argument == "-m":
            return ("module", arguments[index + 1]) if index + 1 < len(arguments) else None
        if argument.startswith("-c") or argument in {"-", "--"}:
            return None
        if argument in {"-W", "-X"}:
            index += 2
        elif argument.startswith("-"):
            index += 1
        else:
            return "script", argument
    return None


def matches_service(executable, arguments, cwd, root, comfy_dir=None):
    if not re.fullmatch(r"pythonw?(?:\d+(?:\.\d+)*)?(?:\.exe)?", Path(executable).name, re.IGNORECASE):
        return False
    entrypoint = _entrypoint(arguments)
    if not entrypoint:
        return False
    root = Path(root).resolve()
    kind, target = entrypoint
    if kind == "module":
        return target == "app.server" and _normalized(cwd) == _normalized(root) and (root / "app/server.py").is_file()
    script = Path(target)
    if not script.is_absolute():
        script = Path(cwd) / script
    comfy_main = (Path(comfy_dir).resolve() if comfy_dir is not None else root / "vendor/ComfyUI") / "main.py"
    return comfy_main.is_file() and _normalized(script) == _normalized(comfy_main)


def inspect_service(pid, root, comfy_dir=None):
    try:
        process = psutil.Process(pid)
        with process.oneshot():
            return matches_service(process.exe(), process.cmdline(), process.cwd(), root, comfy_dir)
    except (psutil.Error, OSError, ValueError):
        # 无法读取或进程已退出时不认领，不能按端口推测归属。
        return False


def _upgrade_services(root):
    """按入口与实际工作目录找服务，覆盖脱离桌面父进程的旧后台。"""
    found = []
    for process in psutil.process_iter(["name"]):
        if not re.fullmatch(r"pythonw?(?:\d+(?:\.\d+)*)?(?:\.exe)?", process.info["name"] or "", re.IGNORECASE):
            continue
        try:
            with process.oneshot():
                if matches_service(process.exe(), process.cmdline(), process.cwd(), root):
                    found.append(process)
        except psutil.NoSuchProcess:
            continue
        except (psutil.AccessDenied, OSError) as exc:
            # 不认领其他用户的进程，但目标运行时无法核验时不能继续覆盖。
            try:
                Path(process.exe()).resolve().relative_to(root)
            except (psutil.Error, OSError, ValueError):
                continue
            raise RuntimeError(f"无法核验目标目录的 Python 进程 PID {process.pid}，升级已停止") from exc
    return found


def stop_for_upgrade(root, timeout=10):
    """仅供安装前使用；确认归属后停止整棵服务树，并核验没有旧后台存活。"""
    root = Path(root).resolve()
    if not (root / "app/server.py").is_file() and not (root / "MiniMax-H3-Workbench.exe").is_file():
        raise ValueError("升级目标不是工作台安装目录")
    services = _upgrade_services(root)
    processes = {}
    for service in services:
        try:
            for process in [*service.children(recursive=True), service]:
                if process.pid != os.getpid():
                    processes[process.pid] = process
        except psutil.NoSuchProcess:
            continue
    # 先退出服务入口，阻止它继续产生工作进程。psutil 核验创建时间，避免 PID 复用误杀。
    ordered = services + [process for process in processes.values() if process not in services]
    for process in ordered:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
        except psutil.AccessDenied as exc:
            raise RuntimeError(f"无法停止旧后台 PID {process.pid}，升级已停止") from exc
    _, alive = psutil.wait_procs(list(processes.values()), timeout=timeout)
    for process in alive:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(alive, timeout=timeout)
    remaining = sorted({process.pid for process in alive} | {process.pid for process in _upgrade_services(root)})
    if remaining:
        raise RuntimeError(f"旧后台仍在运行 PID {remaining}，升级已停止")
    return {"root": str(root), "stopped": sorted(processes), "remaining": []}


if __name__ == "__main__":
    if sys.argv[1] == "--stop-for-upgrade":
        print(json.dumps(stop_for_upgrade(sys.argv[2]), ensure_ascii=False))
    else:
        print(json.dumps({"pid": int(sys.argv[1]), "matches": inspect_service(int(sys.argv[1]), sys.argv[2])}))
