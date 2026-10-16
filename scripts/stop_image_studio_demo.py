"""只停止本次演示记录且入口、目录均匹配的进程，不按端口结束其他服务。"""

from __future__ import annotations

import json
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / ".tmp/image-studio-demo"


def matches(process, role, state):
    with process.oneshot():
        args = process.cmdline()
        cwd = Path(process.cwd()).resolve()
    if not args:
        return False
    if role == "web":
        return (
            cwd == ROOT
            and args[1:4] == ["-m", "uvicorn", "app.server:app"]
            and "--port" in args
            and args[args.index("--port") + 1] == str(state["web_port"])
        )
    expected = (
        DEMO / "ComfyUI/main.py"
        if role == "comfy"
        else ROOT / "scripts/serve_image_studio_workbench_demo.py"
    )
    # -u 等解释器选项不会作为入口；-c/-m 形式在这里不予认领。
    if any(value in args for value in ("-c", "-m")):
        return False
    entry = next((value for value in args[1:] if not value.startswith("-")), "")
    path = Path(entry)
    return (
        bool(entry)
        and (path if path.is_absolute() else cwd / path).resolve() == expected.resolve()
    )


def stop():
    path = DEMO / "processes.json"
    if not path.is_file():
        print("没有本项目的图片创作演示进程记录。")
        return
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    stopped = []
    for role in ("workbench", "web", "comfy"):
        pid = state.get(f"{role}_pid")
        if not pid:
            continue
        try:
            parent = psutil.Process(pid)
            if not matches(parent, role, state):
                print(f"未停止 PID {pid}：入口不属于记录中的演示服务。")
                continue
            candidates = list(reversed(parent.children(recursive=True))) + [parent]
            for process in candidates:
                try:
                    if matches(process, role, state):
                        process.terminate()
                        stopped.append(process)
                except psutil.NoSuchProcess:
                    pass
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(stopped, timeout=10)
    if alive:
        raise RuntimeError("演示进程尚未退出，请检查对应日志；未结束其他程序。")
    print("演示服务已停止；图片、任务记录和视频文件均保留。")


if __name__ == "__main__":
    stop()
