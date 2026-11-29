"""最小生成验证：按工作台自己的启动参数拉起后端，生成一段最小 H3 视频并校验输出。

用途是在修改生成环境后快速确认链路仍然可用：图里只保留一个 608x352、1 秒、
4 步的镜头，采样后用 ffprobe 确认产出的 MP4 可以被解码。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.comfy_client import ComfyClient  # noqa: E402
from app.config import COMFY_OUTPUT_DIR, acceleration_mode  # noqa: E402
from app.h3_workflow import build_prompt, sanitize_request  # noqa: E402

PROMPT_TEXT = "a red apple on a wooden table, static camera"
RESOLUTION = "0.2MP 16:9 - 608x352"


def _read_json(url: str, payload: dict | None = None, timeout: int = 30) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def probe_video(path: Path) -> dict:
    """用随包的 ffprobe 确认文件是真能被解码的视频，而不只是写出来了。"""
    ffprobe = ROOT / "runtime/ffmpeg/ffprobe.exe"
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"输出视频不存在或为空：{path}")
    if not ffprobe.is_file():
        return {"bytes": path.stat().st_size, "duration": None}
    result = subprocess.run(
        [str(ffprobe), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe 无法解码输出视频：{result.stderr.strip()[:400]}")
    duration = float(result.stdout.strip() or 0)
    if duration <= 0:
        raise RuntimeError(f"输出视频时长为 0：{path}")
    return {"bytes": path.stat().st_size, "duration": round(duration, 3)}


def wait_for_result(client: ComfyClient, prompt_id: str, timeout: float, emit) -> dict:
    deadline = time.monotonic() + timeout
    last_state = None
    while time.monotonic() < deadline:
        history = _read_json(f"{client.base_url}/history/{prompt_id}")
        if prompt_id in history:
            return history[prompt_id]
        queue = _read_json(f"{client.base_url}/queue")
        state = (len(queue.get("queue_running") or []), len(queue.get("queue_pending") or []))
        if state != last_state:
            emit(f"队列运行/等待：{state[0]}/{state[1]}")
            last_state = state
        time.sleep(2)
    raise RuntimeError(f"生成在 {timeout:.0f} 秒内没有结束")


def run(mode: str, seed: int | None, timeout: float, emit=print) -> dict:
    client = ComfyClient()
    emit("正在确认生成后端（先补齐并启动本机 ComfyUI）")
    started = time.monotonic()
    client.ensure_running()
    stats = _read_json(f"{client.base_url}/system_stats")
    emit(f"后端就绪：{client.base_url}，用时 {time.monotonic() - started:.1f} 秒")

    request = sanitize_request({
        "mode": "keyframes", "prompt": PROMPT_TEXT, "resolution": RESOLUTION,
        "duration": 1.0, "steps": 4, "seed": seed if seed is not None else "random",
    })
    graph = build_prompt(request, acceleration_mode=mode, nsfw_enabled=False)
    payload = _read_json(f"{client.base_url}/prompt", {"prompt": graph, "client_id": "minimal-generation"})
    prompt_id = payload.get("prompt_id")
    if not prompt_id or payload.get("node_errors"):
        raise RuntimeError(f"任务提交被拒绝：{json.dumps(payload, ensure_ascii=False)[:800]}")
    emit(f"已提交最小生成任务：{prompt_id}（加速方案 {mode}，{RESOLUTION}，1 秒 4 步）")

    started = time.monotonic()
    record = wait_for_result(client, prompt_id, timeout, emit)
    status = record.get("status", {})
    if status.get("status_str") != "success":
        for message in status.get("messages", []):
            if message[0] == "execution_error":
                raise RuntimeError("节点 {} {} 失败：{}".format(
                    message[1].get("node_id"), message[1].get("node_type"),
                    message[1].get("exception_message", "").strip()[:600]))
        raise RuntimeError(f"生成失败：{json.dumps(status, ensure_ascii=False)[:800]}")

    videos = [item for output in record.get("outputs", {}).values()
              for item in output.get("images", []) if item.get("type") == "output"]
    if not videos:
        raise RuntimeError("生成成功但没有视频输出")
    video = videos[0]
    path = COMFY_OUTPUT_DIR / video.get("subfolder", "") / video["filename"]
    details = probe_video(path)
    return {
        "status": "ok", "mode": mode, "seed": request.seed, "prompt_id": prompt_id,
        "backend": client.base_url,
        "backend_argv": stats.get("system", {}).get("argv", []),
        "video": str(path), "elapsed_seconds": round(time.monotonic() - started, 1),
        **details,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", default=None,
                        choices=("standard", "sage_attention", "turbo_8step", "turbo_8step_sage"),
                        help="覆盖加速方案；默认使用设置页解析出的有效方案，"
                             "standard 会走完整 SDPA 路径，覆盖 ARM 上的注意力兼容")
    parser.add_argument("--seed", type=int, default=None,
                        help="固定种子只用于复现；默认每次随机，避免 ComfyUI 直接复用上次缓存")
    parser.add_argument("--timeout", type=float, default=1800, help="等待生成结束的秒数")
    args = parser.parse_args()
    mode = args.mode or acceleration_mode()
    try:
        print(json.dumps(run(mode, args.seed, args.timeout), ensure_ascii=False, indent=2))
    except (RuntimeError, OSError, ValueError, urllib.error.URLError) as error:
        print(json.dumps({"status": "failed", "mode": mode, "error": str(error)}, ensure_ascii=False, indent=2))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
