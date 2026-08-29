from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
COMFY_MODELS = ROOT / "vendor" / "ComfyUI" / "models"

FILES = [
    "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
    "vae/minimax_h3_video_vae_fp16.safetensors",
    "vae/minimax_h3_audio_vae_fp32.safetensors",
    "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
]

MIRRORS = [
    "https://modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/master",
    "https://hf-mirror.com/Comfy-Org/MiniMax-H3/resolve/main",
]
TURBO_MIRRORS = [
    "https://hf-mirror.com/lightx2v/Minimax-h3-Turbo/resolve/main",
    "https://huggingface.co/lightx2v/Minimax-h3-Turbo/resolve/main",
]


def main() -> None:
    for key in ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"]:
        os.environ.pop(key, None)

    COMFY_MODELS.mkdir(parents=True, exist_ok=True)
    for filename in FILES:
        target = COMFY_MODELS / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.stat().st_size > 1024 * 1024:
            print(f"[H3] 已存在，跳过 {target}")
            continue
        mirrors = TURBO_MIRRORS if filename.startswith("loras/") else MIRRORS
        download_with_fallback(filename, target, mirrors)
    print("[H3] 模型准备完成")


def download_with_fallback(filename: str, target: Path, mirrors: list[str]) -> None:
    last_error: Exception | None = None
    for base in mirrors:
        url = f"{base}/{filename}"
        try:
            download_file(url, target)
            return
        except Exception as exc:
            last_error = exc
            print(f"[H3] 镜像失败：{base} -> {exc}", file=sys.stderr)
    raise RuntimeError(f"所有镜像均下载失败：{filename}") from last_error


def download_file(url: str, target: Path) -> None:
    part = target.with_suffix(target.suffix + ".part")
    downloaded = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": "MiniMax-H3-local-web/1.0"}
    if downloaded:
        headers["Range"] = f"bytes={downloaded}-"

    print(f"[H3] 下载 {url}")
    with requests.get(url, stream=True, headers=headers, timeout=60, proxies={}) as response:
        if response.status_code == 416:
            part.replace(target)
            return
        if response.status_code not in (200, 206):
            raise RuntimeError(f"HTTP {response.status_code}")
        if downloaded and response.status_code == 200:
            downloaded = 0
            part.unlink(missing_ok=True)

        total = _expected_total(response, downloaded)
        mode = "ab" if downloaded else "wb"
        start = time.time()
        written = downloaded
        last_print = start
        with open(part, mode + "") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                handle.write(chunk)
                written += len(chunk)
                now = time.time()
                if now - last_print >= 5:
                    print(_progress_line(target.name, written, total, start))
                    last_print = now

    if total and part.stat().st_size < total:
        raise RuntimeError("下载未完成，保留 .part 文件供下次续传")
    part.replace(target)
    print(f"[H3] 完成 {target}")


def _expected_total(response: requests.Response, downloaded: int) -> int | None:
    content_range = response.headers.get("Content-Range")
    if content_range and "/" in content_range:
        try:
            return int(content_range.rsplit("/", 1)[1])
        except ValueError:
            pass
    length = response.headers.get("Content-Length")
    if length and length.isdigit():
        return int(length) + downloaded
    return None


def _progress_line(name: str, written: int, total: int | None, start: float) -> str:
    mb = written / 1024 / 1024
    speed = mb / max(1, time.time() - start)
    if total:
        pct = written / total * 100
        gb_total = total / 1024 / 1024 / 1024
        return f"[H3] {name}: {pct:.1f}% / {gb_total:.2f}GB, {speed:.2f}MB/s"
    return f"[H3] {name}: {mb:.0f}MB, {speed:.2f}MB/s"


if __name__ == "__main__":
    main()
