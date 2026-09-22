"""下载并校验真正的Ref2VA权重；FL2VA不能替代参考模型。支持分块断点续传。"""

import hashlib
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from clone_model_download import fastest_url

ROOT = Path(__file__).resolve().parents[1]
NAME = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
SIZE = 20970379616
SHA = "9255f52b6677845ad238f20dfaafa94727053694127ab7f255c048f0f9365779"
REVISION = "7e75982b97cd5a41d2dcfa1904ee88d0686d6fd1"
URLS = [
    f"https://modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/master/diffusion_models/{NAME}",
    f"https://hf-mirror.com/Comfy-Org/MiniMax-H3/resolve/{REVISION}/diffusion_models/{NAME}",
    f"https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/{REVISION}/diffusion_models/{NAME}",
]


def main():
    target = ROOT / "vendor/ComfyUI/models/diffusion_models" / NAME
    if target.is_file():
        with target.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        if digest == SHA:
            print("Ref2VA已就绪")
            return
        raise ValueError("已有模型校验失败，请检查文件；不覆盖现有模型")
    cache = ROOT / "vendor/clone-downloads/ref2va"
    cache.mkdir(parents=True, exist_ok=True)
    source_url = fastest_url(URLS)
    chunk_size = 512 * 1024 * 1024
    count = (SIZE + chunk_size - 1) // chunk_size

    def download(i):
        start = i * chunk_size
        end = min(SIZE, start + chunk_size) - 1
        path = cache / f"{i:03}.part"
        if path.exists() and path.stat().st_size == end - start + 1:
            return path
        req = urllib.request.Request(
            source_url,
            headers={"Range": f"bytes={start}-{end}", "User-Agent": "MiniMax-H3-clone-installer/1.0"},
        )
        with urllib.request.urlopen(req, timeout=90) as response:
            if response.status != 206 or not response.headers.get(
                "Content-Range", ""
            ).startswith(f"bytes {start}-{end}/"):
                raise ValueError("下载源未返回指定分块")
            with path.open("wb") as out:
                while data := response.read(4 * 1024 * 1024):
                    out.write(data)
        if path.stat().st_size != end - start + 1:
            raise ValueError("分块大小不匹配")
        print(f"分块 {i + 1}/{count} 已完成", flush=True)
        return path

    with ThreadPoolExecutor(max_workers=6) as pool:
        parts = list(pool.map(download, range(count)))
    temporary = target.with_suffix(".safetensors.part")
    h = hashlib.sha256()
    with temporary.open("wb") as out:
        for path in parts:
            with path.open("rb") as source:
                while data := source.read(8 * 1024 * 1024):
                    out.write(data)
                    h.update(data)
    if temporary.stat().st_size != SIZE or h.hexdigest() != SHA:
        raise ValueError("Ref2VA模型SHA-256校验失败")
    temporary.replace(target)
    for path in parts:
        path.unlink()
    print(json.dumps({"model": str(target), "bytes": SIZE, "sha256": SHA}), flush=True)


if __name__ == "__main__":
    main()
