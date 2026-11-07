"""隔离比较真正的 H3 Ref2VA；限分配器预算不等同 3070 Ti 实机。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.h3_workflow import build_prompt, sanitize_request


PROMPT = """subject_definitions:
<Subject 1> is the adult woman in <Picture 1>, with her black hair in a high bun and a beige jacket. Retain her facial features and hairstyle, without the sword.
<Subject 2> is the adult woman in <Picture 2>, with a short black bob, dark lipstick and a black leather jacket. Retain her face, hairstyle and jacket, without the motorcycle.
<Scene 1> is the outdoor turquoise swimming pool in <Picture 3>, with blue and white lane ropes.
summary:
A photorealistic single continuous shot of the two women meeting beside the swimming pool.
retention_analysis:
Use Picture 1 for Subject 1 identity and beige clothing, Picture 2 for Subject 2 identity and black clothing, and Picture 3 for the pool setting. Keep the two women distinct throughout.
detailed_description:
[Shot 1] Medium wide eye-level shot, both women visible from the waist up beside the pool, Subject 1 on the left and Subject 2 on the right. They turn slightly toward each other, smile and exchange a small friendly wave. Gentle natural daylight, calm water, slow subtle camera push-in. Preserve the same faces, hairstyles, clothing and pool across the entire shot. No additional people, sword, motorcycle, cuts or text.
overall_soundscape:
Quiet pool water rippling and light outdoor ambience. No speech.
non_diegetic_music:
N/A"""


def json_write(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def api(base, path, payload=None):
    request = urllib.request.Request(base + path, data=None if payload is None else json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


BOOT = r'''
import sys,os,runpy,json,threading,time
from pathlib import Path
comfy,overlay,metrics,budget=sys.argv[1:5]
sys.path.insert(0,overlay);sys.path.insert(0,comfy)
import torch
total=torch.cuda.get_device_properties(0).total_memory
torch.cuda.set_per_process_memory_fraction(float(budget)*2**30/total)
def monitor():
 while True:
  try:
   item={'time':time.time(),'allocated':torch.cuda.memory_allocated(),'reserved':torch.cuda.memory_reserved(),
     'max_allocated':torch.cuda.max_memory_allocated(),'max_reserved':torch.cuda.max_memory_reserved(),
     'device_total':total,'allocator_budget_gib':float(budget),'gpu_name':torch.cuda.get_device_name()}
   with open(metrics,'a',encoding='utf8') as f:f.write(json.dumps(item)+'\n')
  except Exception:pass
  time.sleep(1)
threading.Thread(target=monitor,daemon=True).start()
sys.argv=[str(Path(comfy)/'main.py'),*sys.argv[5:]]
runpy.run_path(sys.argv[0],run_name='__main__')
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--comfy-dir", type=Path, required=True)
    p.add_argument("--python", type=Path, required=True)
    p.add_argument("--overlay", type=Path, required=True)
    p.add_argument("--input-dir", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--extra-model-dir", type=Path)
    p.add_argument("--base-model-dir", type=Path)
    p.add_argument("--profile", choices=("baseline", "turbo4", "pdd8"), default="baseline")
    p.add_argument("--unet", default="minimax_h3_ref2va_pruned_int8_convrot.safetensors")
    p.add_argument("--encoder", default="qwen3vl_32b_minimax_h3_int8_convrot.safetensors")
    p.add_argument("--vae", default="minimax_h3_video_vae_fp16.safetensors")
    p.add_argument("--budget-gib", type=float, default=5.5)
    p.add_argument("--headroom-gib", type=float, default=2)
    p.add_argument("--max-board-mib", type=int, default=8192)
    p.add_argument("--fast-disk", action="store_true")
    p.add_argument("--disable-pinned-memory", action="store_true")
    p.add_argument("--port", type=int, default=18280)
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--timeout", type=int, default=1800)
    p.add_argument("--memory-node", action="store_true")
    p.add_argument("--tiled-vae", action="store_true")
    args = p.parse_args()
    out = args.output_dir.resolve(); out.mkdir(parents=True, exist_ok=True)
    (out / "user").mkdir(exist_ok=True)
    base = f"http://127.0.0.1:{args.port}"
    try:
        api(base, "/system_stats")
    except (OSError, urllib.error.URLError):
        pass
    else:
        raise RuntimeError("隔离端口已占用，未启动或终止其他服务")
    comfy = args.comfy_dir.resolve()
    if args.profile == "pdd8" and "_pdd_head" not in (comfy / "comfy/ldm/minimax/model.py").read_text(encoding="utf-8"):
        raise RuntimeError("此底座缺少原生PDD多输出头支持，不能只加载LoRA后宣称已使用PDD")
    model_root = args.base_model_dir.resolve() if args.base_model_dir else comfy / "models"
    model_config = {"original": {"base_path": str(model_root), **{k: k for k in ("diffusion_models", "text_encoders", "vae", "loras")}}}
    if args.extra_model_dir:
        model_config["trial"] = {"base_path": str(args.extra_model_dir.resolve()), **{k: k for k in ("diffusion_models", "text_encoders", "vae", "loras")}}
    json_write(out / "model-paths.yaml", model_config)
    command = [str(args.python.resolve()), "-u", "-X", "utf8", "-c", BOOT, str(comfy), str(args.overlay.resolve()),
               str(out / "torch-memory.jsonl"), str(args.budget_gib), "--listen", "127.0.0.1", "--port", str(args.port),
               "--input-directory", str(args.input_dir.resolve()), "--output-directory", str(out / "comfy-output"),
               "--user-directory", str(out / "user"), "--extra-model-paths-config", str(out / "model-paths.yaml"),
               "--database-url", "sqlite:///:memory:", "--disable-auto-launch",
               "--async-offload", "2", "--cache-none", "--reserve-vram", str(args.headroom_gib),
               "--vram-headroom", str(args.headroom_gib), "--disable-all-custom-nodes", "--whitelist-custom-nodes",
               "ComfyUI-KJNodes", "minimax_unbounded_scheduler", "H3-Optimizations", "h3_generation_diagnostics"]
    if "--disable-comfy-compiler" in (comfy / "comfy/cli_args.py").read_text(encoding="utf-8"):
        command.append("--disable-comfy-compiler")
    if args.fast_disk:
        command.append("--fast-disk")
    if args.disable_pinned_memory:
        command.append("--disable-pinned-memory")
    env = os.environ.copy()
    env.update(PYTHONPATH=str(args.overlay.resolve()), PYTHONUTF8="1", MINIMAX_PROJECT_ROOT=str(comfy.parent.parent))
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(key, None)
    configuration = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
    configuration["hardware_note"] = "Allocator budget is not physical 8GB hardware or 3070 Ti timing"
    json_write(out / "configuration.json", configuration)
    report = {"runs": [], "status": "starting"}
    with (out / "backend.log").open("wb") as log:
        process = subprocess.Popen(command, cwd=comfy, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        deadline = time.monotonic() + 180
        while True:
            if process.poll() is not None:
                raise RuntimeError("隔离后端提前退出，请检查 backend.log")
            try:
                stats = api(base, "/system_stats"); break
            except (OSError, urllib.error.URLError):
                if time.monotonic() > deadline: raise TimeoutError("隔离后端启动超时")
                time.sleep(1)
        json_write(out / "system-stats.json", stats)
        json_write(out / "object-info.json", api(base, "/object_info"))
        print("READY", args.profile, flush=True)
        for repeat in range(args.repeats):
            steps = {"baseline": 20, "turbo4": 4, "pdd8": 8}[args.profile]
            req = sanitize_request({"mode": "references", "prompt": PROMPT, "resolution": "0.4MP 16:9 - 864x480",
                "duration": 5, "steps": steps, "seed": 42, "reference_images": [f"ref2va_test_5_{i}.jpg" for i in (1, 2, 3)]})
            graph = build_prompt(req, acceleration_mode="sage_attention", nsfw_enabled=False)
            graph["6"]["inputs"]["unet_name"] = args.unet
            graph["13"]["inputs"]["clip_name"] = args.encoder
            graph["11"]["inputs"]["vae_name"] = args.vae
            if args.profile != "baseline":
                graph["700"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["6", 0], "strength_model": 1.0,
                    "lora_name": "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors" if args.profile == "turbo4"
                    else "MiniMax-H3-Ref2VA-Acc-8Step_pruned_comfy.safetensors"}}
                graph["7"]["inputs"]["model"] = ["700", 0]
                graph["17"]["inputs"]["sampler_name"] = "euler"
            if args.memory_node:
                graph["701"] = {"class_type": "H3MemoryOptimization", "inputs": {"model": ["7", 0], "fused_qkv": "auto",
                    "mlp_memory": "auto", "chunk_rows": 4096, "preserve_precision": True, "precision_mode": "Preserve native",
                    "qkv_streaming_mode": "Auto", "embedding_memory_mode": "Auto", "kitchen_v_memory_mode": "Lower VRAM (slower)"}}
                graph["16"]["inputs"]["model"] = ["701", 0]
            if args.tiled_vae:
                graph["10"]["class_type"] = "VAEDecodeTiled"
                graph["10"]["inputs"].update(tile_size=256, overlap=64, temporal_size=32, temporal_overlap=4)
            graph["92"]["inputs"]["filename_prefix"] = f"{args.profile}-{repeat}"
            json_write(out / f"workflow-{repeat}.json", graph)
            start = time.monotonic(); started_at = time.time()
            try:
                submitted = api(base, "/prompt", {"prompt": graph})
            except urllib.error.HTTPError as error:
                (out / "validation-error.json").write_bytes(error.read()); raise
            prompt_id = submitted["prompt_id"]
            print("SUBMITTED", prompt_id, flush=True)
            samples = []
            while time.monotonic() - start < args.timeout:
                backend_log = (out / "backend.log").read_text(encoding="utf-8", errors="replace")
                if args.profile != "baseline" and "lora key not loaded" in backend_log.lower():
                    raise RuntimeError("加速LoRA存在未加载权重，不将缺少适配器/输出头的结果计为成功")
                info = psutil.Process(process.pid).memory_info()
                board = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                    text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                board_mib = int(board.splitlines()[0].strip())
                samples.append({"elapsed": time.monotonic() - start, "rss": info.rss,
                                "private": getattr(info, "private", None), "board_mib": board_mib})
                json_write(out / f"process-memory-{repeat}.json", samples)
                if board_mib > args.max_board_mib:
                    raise MemoryError(f"整卡显存采样 {board_mib} MiB 超过预算 {args.max_board_mib} MiB")
                history = api(base, "/history/" + prompt_id).get(prompt_id)
                json_write(out / "progress.json", {"profile": args.profile, "repeat": repeat, "pid": process.pid,
                           "prompt_id": prompt_id, "elapsed": time.monotonic() - start, "memory": samples[-1]})
                if history: break
                if process.poll() is not None: raise RuntimeError("生成进程退出")
                time.sleep(2)
            else:
                raise TimeoutError("生成超时；仅终止本轮隔离进程")
            elapsed = time.monotonic() - start
            json_write(out / f"history-{repeat}.json", history)
            json_write(out / f"process-memory-{repeat}.json", samples)
            run = {"repeat": repeat, "prompt_id": prompt_id, "elapsed": elapsed, "started_at": started_at,
                   "peak_rss": max(s["rss"] for s in samples), "peak_board_mib": max(s["board_mib"] for s in samples),
                   "peak_private": max(s["private"] or 0 for s in samples), "status": history["status"]["status_str"]}
            report["runs"].append(run); json_write(out / "report.json", report)
            print("FINISHED", run, flush=True)
            if run["status"] != "success": raise RuntimeError("工作流失败，详见 history")
        report["status"] = "completed"
    except Exception as error:
        report.update(status="failed", error=str(error)); raise
    finally:
        json_write(out / "report.json", report)
        if process.poll() is None:
            process.terminate()
            try: process.wait(timeout=20)
            except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=10)


if __name__ == "__main__":
    main()
