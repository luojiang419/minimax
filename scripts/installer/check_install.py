"""Read-only dependency check, usable with the bundled Python after installation."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["PATH"] = str(ROOT / "runtime/ffmpeg") + os.pathsep + os.environ.get("PATH", "")


def main() -> None:
    import fastapi
    import uvicorn
    import torch
    import torchvision
    import torchaudio
    import triton
    import sageattention
    import comfy_kitchen
    from app import config

    info = {"python": sys.version, "prefix": sys.prefix, "root": str(ROOT),
            "torch": torch.__version__, "cuda": torch.version.cuda,
            "cuda_available": torch.cuda.is_available(), "triton": triton.__version__,
            "fastapi": fastapi.__version__, "web_port": config.WEB_PORT}
    for tool in ("ffmpeg", "ffprobe"):
        result = subprocess.run([str(ROOT / "runtime/ffmpeg" / (tool + ".exe")), "-version"],
                                capture_output=True, text=True, check=True)
        info[tool] = result.stdout.splitlines()[0]
    info["models"] = {str(p.relative_to(ROOT)): p.stat().st_size for p in
                       (ROOT / "vendor/ComfyUI/models").rglob("*.safetensors")}
    if torch.cuda.is_available():
        info["gpu"] = torch.cuda.get_device_name(0)
        x = torch.ones(16, device="cuda")
        assert x.sum().item() == 16
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
