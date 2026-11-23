"""等待本任务 MiniMax 结束，再串行执行 YuE2 / HeartMuLa 并刷新试听页。"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs/music-benchmark"


def wait_minimax():
    path = OUT / "minimax-180s-result.json"
    while True:
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        if state.get("status") in ("success", "error"):
            print("MINIMAX_FINISHED", state["status"], flush=True)
            return
        time.sleep(10)


def run(model):
    manifest = json.loads((OUT / "model-manifest.json").read_text(encoding="utf-8"))
    selected = [
        x
        for x in manifest
        if ("YuE2" in x["repo"] if model == "yue2" else "HeartMuLa" in x["repo"])
    ]
    while not all(
        Path(x["target"]).is_file() and Path(x["target"]).stat().st_size == x["size"]
        for x in selected
    ):
        time.sleep(10)
    print("STARTING", model, flush=True)
    with (OUT / f"{model}-run.log").open("w", encoding="utf-8") as log:
        process = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-u",
                str(Path(__file__).with_name("standalone.py")),
                model,
                "--seconds",
                "300" if model == "yue2" else "180",
            ],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )
    print("FINISHED", model, "exit", process.returncode, flush=True)
    subprocess.run(
        [sys.executable, "-X", "utf8", str(Path(__file__).with_name("report.py"))],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        check=True,
    )


if __name__ == "__main__":
    wait_minimax()
    run("yue2")
    run("heartmula")
