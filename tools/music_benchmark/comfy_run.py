"""在共享 ComfyUI 队列上串行运行并保存可重放的 API 工作流。"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs/music-benchmark"
SONG = json.loads(Path(__file__).with_name("song.json").read_text(encoding="utf-8"))


def node(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def workflow(model, seconds):
    seed = SONG["seed"]
    graph = {
        "1": node(
            "UNETLoader",
            unet_name="minimax_music3_dit_fp16.safetensors"
            if model == "minimax"
            else "acestep_v1.5_xl_turbo_bf16.safetensors",
            weight_dtype="default",
        ),
        "3": node(
            "VAELoader",
            vae_name="minimax_music3_dav.safetensors"
            if model == "minimax"
            else "ace_1.5_vae.safetensors",
        ),
        "5": node("ConditioningZeroOut", conditioning=["4", 0]),
        "7": node(
            "KSampler",
            model=["1", 0],
            seed=seed,
            steps=30 if model == "minimax" else 8,
            cfg=1.7 if model == "minimax" else 1.0,
            sampler_name="euler",
            scheduler="simple",
            positive=["4", 0],
            negative=["5", 0],
            latent_image=["6", 0],
            denoise=1.0,
        ),
        "8": node(
            "VAEDecodeAudioTiled",
            samples=["7", 0],
            vae=["3", 0],
            tile_size=512,
            overlap=64,
        ),
        "9": node(
            "SaveAudio",
            audio=["8", 0],
            filename_prefix=f"music-benchmark/{model}-{seed}-{int(seconds)}s",
        ),
    }
    if model == "minimax":
        graph["2"] = node(
            "CLIPLoader",
            clip_name="minimax_music3_text_encoder_pruned_int8_convrot.safetensors",
            type="minimax",
            device="default",
        )
        graph["4"] = node(
            "MiniMaxMusic3TextEncode",
            clip=["2", 0],
            caption=SONG["caption"],
            lyrics=SONG["lyrics"],
            seed=seed,
            max_duration=seconds,
            cfg_scale=1.7,
            top_k=50,
        )
        graph["6"] = node(
            "EmptyMiniMaxMusic3LatentAudio", seconds=["4", 1], batch_size=1
        )
    else:
        graph["2"] = node(
            "DualCLIPLoader",
            clip_name1="qwen_0.6b_ace15.safetensors",
            clip_name2="qwen_1.7b_ace15.safetensors",
            type="ace",
            device="default",
        )
        graph["4"] = node(
            "TextEncodeAceStepAudio1.5",
            clip=["2", 0],
            tags=SONG["caption"],
            lyrics=SONG["lyrics"],
            seed=seed,
            bpm=SONG["bpm"],
            duration=seconds,
            timesignature="4",
            language="zh",
            keyscale=SONG["key"],
            generate_audio_codes=True,
            cfg_scale=2.0,
            temperature=0.85,
            top_p=0.9,
            top_k=0,
            min_p=0.0,
        )
        graph["6"] = node("EmptyAceStep1.5LatentAudio", seconds=seconds, batch_size=1)
        graph["10"] = node("ModelSamplingAuraFlow", model=["1", 0], shift=3.0)
        graph["7"]["inputs"]["model"] = ["10", 0]
    return graph


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=["minimax", "ace"])
    parser.add_argument("--seconds", type=float, default=SONG["duration_seconds"])
    parser.add_argument("--url", default="http://127.0.0.1:8188")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    graph = workflow(args.model, args.seconds)
    stem = f"{args.model}-{int(args.seconds)}s"
    (OUT / f"{stem}-workflow.json").write_text(
        json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    queue = requests.get(args.url + "/queue", timeout=20).json()
    if queue["queue_running"] or queue["queue_pending"]:
        raise RuntimeError("共享队列正在使用中，未提交试听任务。请待空闲后重跑。")
    # 空闲时清掉已缓存视频模型，让音乐模型使用显存；不停止服务。
    requests.post(
        args.url + "/free",
        json={"unload_models": True, "free_memory": True},
        timeout=60,
    ).raise_for_status()
    started = time.time()
    response = requests.post(
        args.url + "/prompt",
        json={"prompt": graph, "client_id": "music-benchmark"},
        timeout=30,
    )
    if not response.ok:
        (OUT / f"{stem}-validation-error.json").write_text(
            response.text, encoding="utf-8"
        )
        raise RuntimeError(response.text)
    prompt_id = response.json()["prompt_id"]
    result = {
        "model": args.model,
        "prompt_id": prompt_id,
        "seed": SONG["seed"],
        "requested_seconds": args.seconds,
        "started_epoch": started,
        "status": "running",
    }
    status_path = OUT / f"{stem}-result.json"
    print("SUBMITTED", prompt_id, flush=True)
    while True:
        history = (
            requests.get(args.url + "/history/" + prompt_id, timeout=30)
            .json()
            .get(prompt_id)
        )
        result["elapsed_seconds"] = round(time.time() - started, 2)
        if history:
            (OUT / f"{stem}-history.json").write_text(
                json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            result["status"] = history["status"]["status_str"]
            events = {
                name: data["timestamp"]
                for name, data in history["status"]["messages"]
                if name in ("execution_start", "execution_success")
            }
            if "execution_start" in events and "execution_success" in events:
                result["backend_seconds"] = round(
                    (events["execution_success"] - events["execution_start"]) / 1000, 3
                )
            if result["status"] == "success":
                result["audio_files"] = []
                for output in history["outputs"].values():
                    for audio in output.get("audio", []):
                        src = (
                            ROOT
                            / "outputs/comfy"
                            / audio["subfolder"]
                            / audio["filename"]
                        )
                        dst = OUT / (stem + src.suffix)
                        shutil.copy2(src, dst)
                        result["audio_files"].append(str(dst))
            status_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(json.dumps(result, ensure_ascii=False), flush=True)
            if result["status"] != "success":
                raise RuntimeError("ComfyUI 生成失败，详见 history")
            return
        status_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        time.sleep(10)


if __name__ == "__main__":
    main()
