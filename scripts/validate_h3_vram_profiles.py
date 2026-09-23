"""Run isolated H3 depth-control VRAM trials with an OOM/stall watchdog.

Example:
    python scripts/validate_h3_vram_profiles.py --job-id ac2d31da-95f5-4afd-8f80-3e56bb526668
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.h3_workflow import RESOLUTION_PRESETS, build_prompt, duration_to_frame_length, sanitize_request  # noqa: E402

COMFY_DIR = ROOT / "vendor" / "ComfyUI"
INPUT_DIR = COMFY_DIR / "input"
RESULT_DIR = ROOT / "outputs" / "vram-validation"
PORT = 8189
BASE_URL = f"http://127.0.0.1:{PORT}"
PRESETS = {
    "0.4": "0.4MP 16:9 - 864x480",
    "0.6": "0.6MP 16:9 - 1056x608",
    "0.8": "0.8MP 16:9 - 1216x672",
}


def read_json(url: str, *, payload: dict | None = None, timeout: int = 5) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"} if data else {}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def gpu_used_mib() -> int | None:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=True,
        )
        return int(result.stdout.splitlines()[0].strip())
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def stop_backend(process: subprocess.Popen) -> None:
    """Stop only descendants of this trial and a verified orphan on its port."""
    targets = []
    try:
        parent = psutil.Process(process.pid)
        targets = parent.children(recursive=True) + [parent]
    except psutil.NoSuchProcess:
        pass
    for connection in psutil.net_connections(kind="tcp"):
        if not connection.laddr or connection.laddr.port != PORT or connection.pid is None:
            continue
        try:
            listener = psutil.Process(connection.pid)
            command = " ".join(listener.cmdline()).lower()
            if "comfyui" in command and f"--port {PORT}" in command:
                targets.append(listener)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    unique = list(dict.fromkeys(targets))
    for target in unique:
        try:
            target.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    _, alive = psutil.wait_procs(unique, timeout=10)
    for target in alive:
        try:
            target.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    psutil.wait_procs(alive, timeout=10)


def wait_for_vram_release(baseline: int | None, seconds: int = 45) -> int | None:
    last = gpu_used_mib()
    if baseline is None:
        return last
    deadline = time.monotonic() + seconds
    while last is not None and last > baseline + 512 and time.monotonic() < deadline:
        time.sleep(2)
        last = gpu_used_mib()
    return last


def start_backend(log_path: Path, args: argparse.Namespace) -> subprocess.Popen:
    try:
        read_json(f"{BASE_URL}/system_stats", timeout=2)
    except (urllib.error.URLError, TimeoutError, OSError):
        pass
    else:
        raise RuntimeError(f"测试端口 {PORT} 已被占用，拒绝启动第二个后端")
    command = [
        sys.executable, str(args.comfy_dir / "main.py"),
        "--listen", "127.0.0.1", "--port", str(PORT),
        "--lowvram", "--disable-auto-launch",
        "--output-directory", str(ROOT / "outputs" / "comfy"),
        "--reserve-vram", "2", "--vram-headroom", "2",
        "--database-url", "sqlite:///:memory:",
    ]
    if args.input_dir:
        command.extend(["--input-directory", str(args.input_dir)])
    if args.extra_model_paths:
        command.extend(["--extra-model-paths-config", str(args.extra_model_paths)])
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command, cwd=args.comfy_dir, stdout=log, stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stop_backend(process)
            raise RuntimeError(f"测试后端提前退出：{log_path}")
        try:
            read_json(f"{BASE_URL}/system_stats", timeout=2)
            return process
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(1)
    stop_backend(process)
    raise RuntimeError(f"测试后端 90 秒内未就绪：{log_path}")


def load_job(job_id: str) -> dict:
    connection = sqlite3.connect(ROOT / "outputs" / "jobs.sqlite3")
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    finally:
        connection.close()
    if row is None:
        raise ValueError(f"未找到历史任务 {job_id}")
    job = dict(row)
    if not job["depth_control"] or not json.loads(job["reference_videos_json"]):
        raise ValueError("历史任务必须是包含深度视频的复刻任务")
    if job["steps"] != 20:
        raise ValueError("历史任务必须使用 20 步，确保只改变分辨率")
    return job


def prepare_video(job: dict, label: str) -> str:
    preset = PRESETS[label]
    width, height = RESOLUTION_PRESETS[preset]
    source_name = json.loads(job["reference_videos_json"])[0]
    source = INPUT_DIR / source_name
    if not source.is_file():
        raise FileNotFoundError(source)
    relative = f"h3_refs/vram-validation-{job['id']}-{width}x{height}.mp4"
    target = INPUT_DIR / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        return relative
    filters = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,"
        "tpad=stop_mode=clone:stop_duration=1"
    )
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-i", str(source),
        "-vf", filters, "-frames:v", str(duration_to_frame_length(job["duration"])),
        "-an", "-crf", "0", str(target),
    ], check=True)
    return relative


def build_trial_prompt(job: dict, label: str, video_name: str, args: argparse.Namespace) -> dict:
    request = sanitize_request({
        "mode": job["mode"], "prompt": job["prompt"],
        "resolution": PRESETS[label], "duration": job["duration"],
        "steps": 20, "seed": job["seed"],
        "reference_images": json.loads(job["reference_images_json"]),
        "reference_videos": [video_name], "depth_control": True,
    })
    prompt = build_prompt(
        request, acceleration_mode=args.acceleration_mode or job["acceleration_mode"],
        nsfw_enabled=bool(job["nsfw_enabled"]), nsfw_profile=job["nsfw_profile"],
    )
    residency = args.aimdo_residency or ("0 blocks" if args.aimdo_zero_residency else None)
    if args.h3_memory_optimization and "503" not in prompt:
        model_input = prompt["502"]["inputs"]["model"]
        prompt["502"]["inputs"]["low_vram"] = True
        prompt["502"]["inputs"]["low_vram_chunk_rows"] = args.chunk_rows
        prompt["503"] = {
            "class_type": "H3MemoryOptimization",
            "inputs": {
                "model": model_input,
                "fused_qkv": "auto",
                "mlp_memory": "auto",
                "chunk_rows": args.chunk_rows,
                "preserve_precision": True,
                "precision_mode": "Preserve native",
                "qkv_streaming_mode": args.qkv_streaming_mode,
                "embedding_memory_mode": "Auto",
                "kitchen_v_memory_mode": "Lower VRAM (slower)",
            },
        }
        optimized_model = ["503", 0]
        if residency:
            prompt["504"] = {
                "class_type": "H3AIMDOResidencyLimiter",
                "inputs": {"model": optimized_model, "residency": residency},
            }
            optimized_model = ["504", 0]
        prompt["502"]["inputs"]["model"] = optimized_model
    elif "503" in prompt:
        prompt["503"]["inputs"]["chunk_rows"] = args.chunk_rows
        prompt["503"]["inputs"]["qkv_streaming_mode"] = args.qkv_streaming_mode
        prompt["502"]["inputs"]["low_vram_chunk_rows"] = args.chunk_rows
        if residency:
            prompt["504"]["inputs"]["residency"] = residency
    return prompt


def latest_step(log_text: str) -> int:
    steps = [int(value) for value in re.findall(r"(?<!\d)(\d+)/20\b", log_text)]
    return max(steps, default=0)


def run_trial(job: dict, label: str, baseline: int | None, args: argparse.Namespace) -> dict:
    started = time.time()
    video_name = prepare_video(job, label)
    prompt = build_trial_prompt(job, label, video_name, args)
    log_path = RESULT_DIR / f"{label}mp.log"
    process = start_backend(log_path, args)
    result = {
        "resolution": PRESETS[label], "duration": job["duration"],
        "steps": 20, "status": "unknown", "last_step": 0,
        "peak_gpu_used_mib": baseline, "log": str(log_path),
        "acceleration_mode": args.acceleration_mode or job["acceleration_mode"],
        "qkv_streaming_mode": args.qkv_streaming_mode if args.h3_memory_optimization else None,
        "aimdo_residency": prompt.get("504", {}).get("inputs", {}).get(
            "residency", "stock"
        ),
    }
    print(f"[{label}MP] 后端已启动，提交 20 步任务", flush=True)
    try:
        response = read_json(
            f"{BASE_URL}/prompt",
            payload={"prompt": prompt, "client_id": f"vram-validation-{label}"},
            timeout=30,
        )
        prompt_id = response.get("prompt_id")
        if not prompt_id or response.get("node_errors"):
            raise RuntimeError(f"ComfyUI 拒绝任务: {response}")
        result["prompt_id"] = prompt_id
        last_change = time.monotonic()
        last_step = 0
        sampler_started = False
        pressure_started = None
        deadline = time.monotonic() + args.max_seconds
        while time.monotonic() < deadline:
            time.sleep(5)
            if process.poll() is not None:
                result["status"] = "backend_exited"
                break
            used = gpu_used_mib()
            if used is not None:
                result["peak_gpu_used_mib"] = max(result["peak_gpu_used_mib"] or 0, used)
            text = log_path.read_text(encoding="utf-8", errors="replace")
            if re.search(r"torch\.OutOfMemoryError|Allocation on device .*out of memory|CUDA out of memory", text, re.I):
                result["status"] = "oom"
                break
            step = latest_step(text)
            if step > last_step:
                last_step = step
                result["last_step"] = step
                last_change = time.monotonic()
                print(f"[{label}MP] 采样 {step}/20，GPU {used} MiB", flush=True)
                if args.stop_after_step and step >= args.stop_after_step:
                    result["status"] = "probe_complete"
                    break
            if not sampler_started and "Model Initializing" in text:
                sampler_started = True
                last_change = time.monotonic()
            try:
                history = read_json(f"{BASE_URL}/history/{prompt_id}", timeout=5)
            except (urllib.error.URLError, TimeoutError, OSError):
                history = {}
            if prompt_id in history:
                record = history[prompt_id]
                status = record.get("status", {}).get("status_str")
                result["status"] = "success" if status == "success" else "error"
                result["comfy_status"] = status
                outputs = record.get("outputs", {})
                result["outputs"] = [
                    item.get("filename") for value in outputs.values()
                    for item in value.get("images", []) + value.get("videos", [])
                ]
                if status != "success":
                    messages = record.get("status", {}).get("messages", [])
                    result["error"] = str(messages[-1])[:1200] if messages else "ComfyUI 任务失败"
                break
            if used is not None and used >= 16000:
                pressure_started = pressure_started or time.monotonic()
            else:
                pressure_started = None
            if pressure_started and time.monotonic() - pressure_started >= args.pressure_stall_seconds and time.monotonic() - last_change >= args.pressure_stall_seconds:
                result["status"] = "vram_pressure_stall"
                break
            if time.monotonic() - last_change >= (args.stall_seconds if sampler_started else args.setup_stall_seconds):
                result["status"] = "stalled"
                break
        else:
            result["status"] = "total_timeout"
    except Exception as exc:
        result["status"] = "harness_error"
        result["error"] = str(exc)
    finally:
        stop_backend(process)
        result["gpu_used_after_stop_mib"] = wait_for_vram_release(baseline)
        result["elapsed_seconds"] = round(time.time() - started, 1)
        print(
            f"[{label}MP] {result['status']}，最后 {result['last_step']}/20，"
            f"峰值 {result['peak_gpu_used_mib']} MiB，结束后 {result['gpu_used_after_stop_mib']} MiB",
            flush=True,
        )
    return result


def main() -> None:
    global INPUT_DIR, RESULT_DIR
    parser = argparse.ArgumentParser()
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--profiles", nargs="+", choices=PRESETS, default=list(PRESETS))
    parser.add_argument("--stall-seconds", type=int, default=300)
    parser.add_argument("--setup-stall-seconds", type=int, default=600)
    parser.add_argument("--pressure-stall-seconds", type=int, default=120)
    parser.add_argument("--max-seconds", type=int, default=2700)
    parser.add_argument("--comfy-dir", type=Path, default=COMFY_DIR)
    parser.add_argument("--input-dir", type=Path, default=INPUT_DIR)
    parser.add_argument("--extra-model-paths", type=Path)
    parser.add_argument("--result-dir", type=Path, default=RESULT_DIR)
    parser.add_argument("--h3-memory-optimization", action="store_true")
    parser.add_argument("--aimdo-zero-residency", action="store_true")
    parser.add_argument(
        "--aimdo-residency",
        choices=["stock", "0 blocks", "1 block", "2 blocks", "4 blocks"],
    )
    parser.add_argument("--stop-after-step", type=int)
    parser.add_argument("--acceleration-mode", choices=["standard", "sage_attention"])
    parser.add_argument("--qkv-streaming-mode", choices=["Auto", "Forced"], default="Auto")
    parser.add_argument("--chunk-rows", type=int, default=2048)
    args = parser.parse_args()
    args.comfy_dir = args.comfy_dir.resolve()
    args.input_dir = args.input_dir.resolve()
    if args.extra_model_paths:
        args.extra_model_paths = args.extra_model_paths.resolve()
    INPUT_DIR = args.input_dir
    RESULT_DIR = args.result_dir.resolve()
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    job = load_job(args.job_id)
    baseline = gpu_used_mib()
    print(f"基线 GPU 占用 {baseline} MiB；历史任务 {args.job_id}", flush=True)
    results = []
    try:
        for label in args.profiles:
            results.append(run_trial(job, label, baseline, args))
            (RESULT_DIR / "results.json").write_text(
                json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8",
            )
    finally:
        for relative in [
            f"h3_refs/vram-validation-{job['id']}-{RESOLUTION_PRESETS[PRESETS[label]][0]}x{RESOLUTION_PRESETS[PRESETS[label]][1]}.mp4"
            for label in args.profiles
        ]:
            (INPUT_DIR / relative).unlink(missing_ok=True)
    print(f"结果：{RESULT_DIR / 'results.json'}", flush=True)


if __name__ == "__main__":
    main()
