"""生成源视频、深度与实际输出的同时间对照，并记录媒体元数据。"""

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("task_id")
    parser.add_argument("--task-root", type=Path, default=ROOT / "outputs/clone")
    args = parser.parse_args()
    task = json.loads(
        (args.task_root / args.task_id / "task.json").read_text(encoding="utf-8")
    )
    depth = ROOT / "outputs/clone" / task["request"]["depth_id"]
    output = ROOT / "outputs/clone-consistency-validation" / args.task_id
    output.mkdir(parents=True, exist_ok=True)
    paths = {
        "source": depth / "clip.mp4",
        "depth": depth / "depth/depth-preview.mp4",
        "result": ROOT / "outputs/web" / Path(task["result"]["video"]).name,
    }
    report = {
        "task_id": args.task_id,
        "seed": task["request"].get("seed"),
        "steps": task["request"]["steps"],
        "media": {},
    }
    for name, path in paths.items():
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        report["media"][name] = json.loads(probe.stdout)
        cuts = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-i",
                str(path),
                "-vf",
                "select='gt(scene,0.18)',showinfo",
                "-an",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        report["media"][name]["candidate_cut_times"] = [
            float(value) for value in re.findall(r"pts_time:([\d.]+)", cuts.stderr)
        ]
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(path),
                "-vf",
                "fps=2,scale=192:256,tile=10x1",
                "-frames:v",
                "1",
                str(output / f"{name}.jpg"),
            ],
            check=True,
        )
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(output)


if __name__ == "__main__":
    main()
