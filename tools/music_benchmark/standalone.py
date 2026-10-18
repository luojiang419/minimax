"""隔离依赖下调用 YuE2 / HeartMuLa；不改变运行中的 ComfyUI 进程。"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs/music-benchmark"
sys.path.insert(0, str(ROOT / "runtime/music-python"))
SONG = json.loads(Path(__file__).with_name("song.json").read_text(encoding="utf-8"))


def yue(check, seconds, score_path=None):
    sys.path.insert(0, str(ROOT / "vendor/ComfyUI"))
    sys.path.insert(0, str(ROOT / "third_party/music/YuE2-ComfyUI"))
    os.environ["YUE2_MODELS_ROOT"] = str(ROOT / "vendor/ComfyUI/models")
    os.environ["YUE2_CONSOLE_PROGRESS"] = "0"
    os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
    import folder_paths

    folder_paths.set_output_directory(str(OUT))
    import soundfile as sf
    import torch
    from yue2_comfy.constants import DEFAULT_OPTIONS
    from yue2_comfy.nodes import YuE2GenerateSong

    if check:
        print("YUE_IMPORT_OK", flush=True)
        return
    settings = {
        **DEFAULT_OPTIONS,
        "max_seconds": seconds,
        "cot": "full",
        "offload": "on",
        "download": "off",
        "quantization": "int8",
        "keep_model_loaded": False,
    }
    stem = "yue2-full" if score_path else "yue2"
    score_input = Path(score_path).read_text(encoding="utf-8") if score_path else ""
    (OUT / f"{stem}-settings.json").write_text(
        json.dumps(settings, indent=2), encoding="utf-8"
    )
    with torch.inference_mode():
        output = YuE2GenerateSong().generate(
            style=SONG["caption"],
            lyrics=SONG["lyrics"],
            seed=SONG["seed"],
            options=settings,
            score_abc=score_input,
        )
    audio, score = output["result"]
    sf.write(
        OUT / f"{stem}.wav",
        audio["waveform"].squeeze(0).float().cpu().numpy().T,
        audio["sample_rate"],
        subtype="PCM_24",
    )
    (OUT / f"{stem}-score.abc").write_text(score, encoding="utf-8")


def heart(check, seconds):
    sys.path.insert(0, str(ROOT / "third_party/music/heartlib/src"))
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    import soundfile as sf
    import torch
    from heartlib import HeartMuLaGenPipeline

    if check:
        print("HEART_IMPORT_OK", flush=True)
        return

    class LocalPipeline(HeartMuLaGenPipeline):
        def _apply_compile(self, model):
            # Windows 首次试听采用 eager，避免与共享环境的 Triton 编译链绑定。
            pass

        def _forward(self, model_inputs, **kwargs):
            # KV 缓存只覆盖本轮可能访问的位置，避免固定 8192 在 16GB 卡上溢出。
            needed = (
                model_inputs["tokens"].shape[1]
                + kwargs["max_audio_length_ms"] // 80
                + 4
            )
            capacity = ((needed + 127) // 128) * 128
            model = self.mula
            model.backbone.max_seq_len = min(model.backbone.max_seq_len, capacity)
            print(
                f"HeartMuLa backbone cache positions: {model.backbone.max_seq_len}",
                flush=True,
            )
            return super()._forward(model_inputs, **kwargs)

        def postprocess(self, model_outputs, save_path):
            frames = model_outputs["frames"].to(self.codec_device)
            wav = self.codec.detokenize(frames)
            sf.write(save_path, wav.float().cpu().numpy().T, 48000, subtype="PCM_24")
            self._unload()

    torch.manual_seed(SONG["seed"])
    pipe = LocalPipeline.from_pretrained(
        str(ROOT / "models/music/heartmula"),
        device={"mula": torch.device("cuda"), "codec": torch.device("cuda")},
        dtype={"mula": torch.bfloat16, "codec": torch.float32},
        version="3B",
        lazy_load=True,
    )
    with torch.inference_mode():
        pipe(
            {"lyrics": SONG["lyrics"], "tags": SONG["heartmula_tags"]},
            max_audio_length_ms=int(seconds * 1000),
            save_path=str(OUT / "heartmula.wav"),
            topk=50,
            temperature=1.0,
            cfg_scale=1.5,
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=["yue2", "heartmula"])
    parser.add_argument("--check-imports", action="store_true")
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--score", help="YuE2 沿用已有 ABC 谱面，跳过再次作曲")
    args = parser.parse_args()
    # ComfyUI 内部有自己的参数解析器，不向它传入本脚本的参数。
    sys.argv = [sys.argv[0]]
    OUT.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    result = {
        "model": args.model,
        "status": "running",
        "seed": SONG["seed"],
        "requested_seconds": args.seconds,
        "started_epoch": time.time(),
    }
    stem = "yue2-full" if args.model == "yue2" and args.score else args.model
    status = OUT / f"{stem}-result.json"
    if not args.check_imports:
        status.write_text(json.dumps(result, indent=2), encoding="utf-8")
    try:
        if not args.check_imports:
            import requests

            queue = requests.get("http://127.0.0.1:8188/queue", timeout=20).json()
            if queue["queue_running"] or queue["queue_pending"]:
                raise RuntimeError("共享 GPU 上有 ComfyUI 任务，未启动独立推理。")
            requests.post(
                "http://127.0.0.1:8188/free",
                json={"unload_models": True, "free_memory": True},
                timeout=60,
            ).raise_for_status()
        if args.model == "yue2":
            yue(args.check_imports, args.seconds, args.score)
        else:
            heart(args.check_imports, args.seconds)
        result.update(
            status="success",
            elapsed_seconds=round(time.time() - result["started_epoch"], 2),
            audio_files=[str(OUT / (stem + ".wav"))],
        )
    except BaseException as error:
        result.update(
            status="error",
            elapsed_seconds=round(time.time() - result["started_epoch"], 2),
            error=str(error),
            traceback=traceback.format_exc(),
        )
        raise
    finally:
        if not args.check_imports:
            status.write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )


if __name__ == "__main__":
    main()
