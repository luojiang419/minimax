"""本机Qwen真实参考分类验证，保留输入、裁切和JSON证据。"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.clone_center import GPU_LOCK
from app.process_lock import InterProcessLock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--case",
        choices=["single", "triptych", "no-separators", "different-people", "grid"],
    )
    args_cli = parser.parse_args()
    out = ROOT / "outputs/clone-reference-semantics"
    out.mkdir(parents=True, exist_ok=True)
    sheet = ROOT / "outputs/clone/6df846ca59d34d50afe385feb8af666f/image.png"
    primary = (
        ROOT
        / "outputs/clone/39d5a217f62b4480a486cf8587b7a4ae/references/person-1-1-1.png"
    )
    with Image.open(sheet) as image:
        width, height = image.size
        panels = [
            image.crop(
                (int(width * i / 3) + 12, 0, int(width * (i + 1) / 3) - 12, height)
            )
            for i in range(3)
        ]
        no_lines = Image.new("RGB", (sum(p.width for p in panels), height))
        offset = 0
        for panel in panels:
            no_lines.paste(panel, (offset, 0))
            offset += panel.width
        no_lines.save(out / "no-separators.png")
        grid = Image.new("RGB", (panels[0].width * 2, height * 2), "white")
        for index, panel in enumerate(panels):
            grid.paste(panel, ((index % 2) * panels[0].width, (index // 2) * height))
        grid.save(out / "grid.png")
    cases = {
        "single": primary,
        "triptych": sheet,
        "no-separators": out / "no-separators.png",
    }
    old = json.loads(
        (ROOT / "outputs/clone/382e6aec98804013883c9119a5dba332/task.json").read_text(
            encoding="utf-8"
        )
    )
    source = ROOT / "outputs/clone" / old["request"]["depth_id"] / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(source),
            "-frames:v",
            "1",
            str(out / "group.jpg"),
        ],
        check=True,
    )
    cases["different-people"] = out / "group.jpg"
    cases["grid"] = out / "grid.png"
    results = []
    for name, image_path in cases.items():
        if args_cli.case and args_cli.case != name:
            continue
        directory = out / name
        directory.mkdir(exist_ok=True)
        args = directory / "input.json"
        args.write_text(
            json.dumps(
                {
                    "reference_images": [str(image_path)],
                    "reference_groups": [[{"asset_id": name, "path": str(image_path)}]],
                    "directory": str(directory),
                    "gpu_layers": 99,
                }
            ),
            encoding="utf-8",
        )
        with InterProcessLock(GPU_LOCK, 7200):
            httpx.post(
                "http://127.0.0.1:8188/free",
                json={"unload_models": True, "free_memory": True},
                timeout=60,
            ).raise_for_status()
            result = subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    str(ROOT / "app/clone_worker.py"),
                    "analyze",
                    str(args),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
        (directory / "worker.log").write_text(
            result.stdout + result.stderr, encoding="utf-8"
        )
        report_path = directory / "reference-plan.json"
        report = (
            json.loads(report_path.read_text(encoding="utf-8"))
            if report_path.exists()
            else {}
        )
        entry = {
            "case": name,
            "exit_code": result.returncode,
            "status": report.get("status"),
            "kinds": [asset["raw"].get("kind") for asset in report.get("assets", [])],
            "error": report.get("error"),
        }
        print(json.dumps(entry, ensure_ascii=False), flush=True)
        results.append(entry)
    (
        out / (f"results-{args_cli.case}.json" if args_cli.case else "results.json")
    ).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
