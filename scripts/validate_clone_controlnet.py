"""独立ControlNet真实诊断；使用同一GPU锁，保存完整图与输出位置。"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.clone_center import GPU_LOCK
from app.comfy_client import ComfyClient
from app.config import COMFY_INPUT_DIR
from app.h3_workflow import build_prompt, duration_to_frame_length, sanitize_request
from app.process_lock import InterProcessLock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20260923)
    parser.add_argument("--duration", type=float, default=2)
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--strength", type=float, default=1)
    args = parser.parse_args()
    name = f"control-{args.seed}-{args.duration}-{args.strength}"
    out = ROOT / "outputs/clone-consistency-validation" / name
    out.mkdir(parents=True, exist_ok=True)
    aligned = COMFY_INPUT_DIR / "h3_refs" / f"{name}.mp4"
    frames = duration_to_frame_length(args.duration)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(
                ROOT
                / "outputs/clone/690350b72eb749d1b4ec11418983711e/depth/depth-preview.mp4"
            ),
            "-vf",
            f"trim=duration={args.duration},setpts=PTS-STARTPTS,scale=480:640,tpad=stop_mode=clone:stop_duration=1",
            "-frames:v",
            str(frames),
            "-an",
            "-crf",
            "0",
            str(aligned),
        ],
        check=True,
    )
    trial = json.loads(
        (ROOT / "outputs/clone/f19f87e1195a4421b9207fa939f05aa0/task.json").read_text(
            encoding="utf-8"
        )
    )
    prompt_text = trial["request"]["prompt"]
    if args.duration == 2:
        start = prompt_text.index("[Shot 2]")
        end = prompt_text.index("overall_soundscape")
        prompt_text = prompt_text[:start] + prompt_text[end:]
    request = sanitize_request(
        {
            "mode": "references",
            "prompt": prompt_text,
            "resolution": "0.3MP 3:4 - 480x640",
            "duration": args.duration,
            "steps": args.steps,
            "seed": args.seed,
            "reference_images": [
                "h3_refs/clone-f19f87e1195a4421b9207fa939f05aa0-1.png"
            ],
            "reference_videos": ["h3_refs/" + aligned.name],
        }
    )
    graph = build_prompt(
        request, acceleration_mode="sage_attention", nsfw_enabled=False
    )
    graph["501"] = {
        "class_type": "H3FunControlLoader",
        "inputs": {
            "control_net_name": "minimax_h3_fun_controlnet_union_pruned_bf16.safetensors"
        },
    }
    graph["502"] = {
        "class_type": "H3FunControlApply",
        "inputs": {
            "model": graph["16"]["inputs"]["model"],
            "control_net": ["501", 0],
            "vae": ["11", 0],
            "control_video": ["311", 0],
            "strength": args.strength,
            "start_percent": 0,
            "end_percent": 1,
        },
    }
    graph["16"]["inputs"]["model"] = ["502", 0]
    (out / "graph.json").write_text(json.dumps(graph, indent=2), encoding="utf-8")
    with InterProcessLock(GPU_LOCK, 7200):
        video = ComfyClient().run_prompt(
            graph,
            on_progress=lambda percent, message: print(percent, message, flush=True),
        )
    (out / "result.json").write_text(
        json.dumps(
            {
                "video": str(video),
                "seed": args.seed,
                "duration": args.duration,
                "strength": args.strength,
            }
        ),
        encoding="utf-8",
    )
    print(video, flush=True)


if __name__ == "__main__":
    main()
