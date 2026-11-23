"""工作台共用 VOSR2 入口：自动补齐、隔离推理、成功后原子归档。"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from .clone_depth_runtime import FLAGS, find_tool
from .vosr_runtime import prepare_models, worker_command
from .worker_lifetime import WorkerLifetime

ROOT = Path(__file__).resolve().parents[1]


def run_vosr_upscale(
    source: Path,
    target: Path,
    settings: dict,
    emit=lambda *_: None,
    *,
    root: Path = ROOT,
) -> dict:
    source, target, root = Path(source), Path(target), Path(root)
    if source.resolve() == target.resolve():
        raise ValueError("VOSR 2.0 输出不能覆盖原片")
    if not source.is_file():
        raise FileNotFoundError(source)
    command = worker_command(root, emit)
    ffmpeg, ffprobe = find_tool(root, "ffmpeg"), find_tool(root, "ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("VOSR 2.0 缺少辅助运行时中的 FFmpeg/FFprobe")
    bundle = prepare_models(root, emit)
    staging = target.parent / ".vosr2-tmp"
    staging.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="job-", dir=staging) as directory:
        directory = Path(directory)
        output = directory / "output.mp4"
        task = directory / "task.json"
        task.write_text(
            json.dumps(
                {
                    "source": str(source.resolve()),
                    "output": str(output),
                    "bundle": str(bundle),
                    "ffmpeg": ffmpeg,
                    "ffprobe": ffprobe,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        process = None
        lifetime = None
        result = None
        with (directory / "worker.log").open("w+", encoding="utf-8") as errors:
            try:
                process = subprocess.Popen(
                    command + [str(task)],
                    cwd=root,
                    env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                    stdout=subprocess.PIPE,
                    stderr=errors,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=FLAGS,
                )
                lifetime = WorkerLifetime(process.pid)
                for line in process.stdout:
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    if "result" in data:
                        result = data["result"]
                    elif "message" in data:
                        emit(data["percent"], data["message"])
                if process.wait() != 0:
                    errors.seek(0)
                    raise RuntimeError("VOSR 2.0 超分失败：" + errors.read()[-2000:])
                if not result or not output.is_file() or output.stat().st_size == 0:
                    raise RuntimeError("VOSR 2.0 未生成完整视频")
                output.replace(target)
                return result
            finally:
                if process is not None:
                    if process.poll() is None:
                        process.kill()
                    process.wait()
                    if process.stdout:
                        process.stdout.close()
                if lifetime is not None:
                    lifetime.close()
