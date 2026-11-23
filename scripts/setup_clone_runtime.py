"""部署克隆中心本机模型；权重/二进制写入Git忽略目录，既有资源不重复下载。"""

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from clone_model_download import download_file

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path("E:/APP/SHIYIN-AI/tools/video-depth-lab")
MANIFEST = json.loads((ROOT / "scripts/clone-models.json").read_text(encoding="utf-8"))


def download(url, target):
    target = Path(target)
    if target.exists():
        print("已有", target.name, flush=True)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    with urllib.request.urlopen(url, timeout=90) as response, part.open("wb") as out:
        shutil.copyfileobj(response, out, 4 * 1024 * 1024)
    part.replace(target)
    print("下载完成", target.name, target.stat().st_size, flush=True)
    return target


def install_llama():
    target = ROOT / "vendor/clone-llama"
    if (target / "ready.json").exists():
        return
    target.mkdir(parents=True, exist_ok=True)
    for name in (
        "llama-b11100-bin-win-cuda-12.4-x64.zip",
        "cudart-llama-bin-win-cuda-12.4-x64.zip",
    ):
        archive = download(
            "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/clone-deps/" + name,
            ROOT / "vendor/clone-downloads" / name,
        )
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if not info.is_dir():
                    with (
                        z.open(info) as src,
                        (target / Path(info.filename).name).open("wb") as dst,
                    ):
                        shutil.copyfileobj(src, dst)
    (target / "ready.json").write_text(
        json.dumps({"release": "b11100"}), encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description="部署克隆中心模型与运行时")
    parser.add_argument(
        "--with-h3-reference", action="store_true", help="同时部署约21GB的H3 Ref2VA权重"
    )
    parser.add_argument("--depth-only", action="store_true", help="仅按需准备深度模型与运行时")
    parser.add_argument("--depth-model", choices=["small", "base"], default="small")
    args = parser.parse_args()
    if args.depth_only:
        sys.path.insert(0, str(ROOT))
        from app.clone_depth_runtime import prepare_depth

        prepare_depth(ROOT, args.depth_model, emit=lambda percent, message: print(f"{percent}% {message}", flush=True))
        return
    depth_files = {
        name.removeprefix("depth/"): spec["urls"][0]
        for name, spec in MANIFEST["models"].items() if name.startswith("depth/")
    }
    for name, url in depth_files.items():
        target = ROOT / "models/clone/depth" / name
        if target.exists():
            continue
        source = SOURCE / "runtime/models" / name
        if source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        else:
            expected = MANIFEST["models"][f"depth/{name}"]
            download_file([url], target, expected["size"], expected["sha256"])
    projector = Path(
        "E:/data/LMmodel/lmstudio-community/Qwen3-VL-4B-Instruct-GGUF/mmproj-Qwen3-VL-4B-Instruct-F16.gguf"
    )
    qwen = ROOT / "models/clone/qwen"
    qwen.mkdir(parents=True, exist_ok=True)
    if not (qwen / "mmproj.gguf").exists():
        if projector.is_file():
            shutil.copy2(projector, qwen / "mmproj.gguf")
        else:
            download_file(
                [
                    "https://modelscope.cn/models/lmstudio-community/Qwen3-VL-4B-Instruct-GGUF/resolve/master/mmproj-Qwen3-VL-4B-Instruct-F16.gguf",
                    "https://hf-mirror.com/lmstudio-community/Qwen3-VL-4B-Instruct-GGUF/resolve/9eaf9988fe9b5e33541dc614622c36d5e90dd509/mmproj-Qwen3-VL-4B-Instruct-F16.gguf",
                    "https://huggingface.co/lmstudio-community/Qwen3-VL-4B-Instruct-GGUF/resolve/9eaf9988fe9b5e33541dc614622c36d5e90dd509/mmproj-Qwen3-VL-4B-Instruct-F16.gguf",
                ],
                qwen / "mmproj.gguf",
                MANIFEST["models"]["qwen/mmproj.gguf"]["size"],
                MANIFEST["models"]["qwen/mmproj.gguf"]["sha256"],
            )
    print("深度与视觉投影模型已就绪", flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = [
            pool.submit(install_llama),
            pool.submit(
                download_file,
                [
                    "https://modelscope.cn/models/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/master/Qwen3VL-4B-Instruct-Q4_K_M.gguf",
                    "https://hf-mirror.com/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/"
                    + MANIFEST["qwen_revision"]
                    + "/Qwen3VL-4B-Instruct-Q4_K_M.gguf",
                    "https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/"
                    + MANIFEST["qwen_revision"]
                    + "/Qwen3VL-4B-Instruct-Q4_K_M.gguf",
                ],
                qwen / "Qwen3-VL-4B-Q4_K_M.gguf",
                MANIFEST["models"]["qwen/Qwen3-VL-4B-Q4_K_M.gguf"]["size"],
                MANIFEST["models"]["qwen/Qwen3-VL-4B-Q4_K_M.gguf"]["sha256"],
            ),
            pool.submit(
                download_file,
                ["https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/clone-deps/RealESRGAN_x2plus.pth"],
                ROOT / "models/clone/upscale/RealESRGAN_x2plus.pth",
                MANIFEST["models"]["upscale/RealESRGAN_x2plus.pth"]["size"],
                MANIFEST["models"]["upscale/RealESRGAN_x2plus.pth"]["sha256"],
            ),
        ]
        for task in tasks:
            task.result()
    for name, expected in MANIFEST["models"].items():
        path = ROOT / "models/clone" / name
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        if path.stat().st_size != expected["size"] or digest != expected["sha256"]:
            raise ValueError("模型校验失败：" + name)
    print("所有模型SHA-256与大小校验通过", flush=True)
    sys.path.insert(0, str(ROOT))
    from app.clone_control_runtime import prepare_control

    prepare_control(ROOT)
    if args.with_h3_reference:
        from download_clone_reference_model import main as install_reference

        install_reference()


if __name__ == "__main__":
    main()
