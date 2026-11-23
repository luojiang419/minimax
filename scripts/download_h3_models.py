from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
COMFY_MODELS = ROOT / "vendor" / "ComfyUI" / "models"

FILES = [
    "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors",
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
NSFW_FILENAME = "AfterMidnight_ref2va_h3_sexytime_rank64-v1.2.safetensors"
NSFW_REVISION = "4b325f60229c136b97501f5830bb277aace738b6"
NSFW_SIZE = 1_192_828_320
NSFW_SHA256 = "82226a7c7f0b4631092f9270fa33d078c985a2d757895fcbe8f3fca8881bef59"
NSFW_MIRRORS = [
    f"https://hf-mirror.com/SexGod1979/AfterMidnight-MiniMax-H3-NSFW/resolve/{NSFW_REVISION}",
]
NAUGHTYTIMES_FILENAME = "SexGod_NaughtyTimes_v3_rank64_pruned_NOADALN.safetensors"
NAUGHTYTIMES_REVISION = "cc027ae9e393578cf646f228d37c29b81bbf6cce"
NAUGHTYTIMES_SIZE = 596_446_152
NAUGHTYTIMES_SHA256 = "22466f81d4dc6a990e810aa2a57edf579015acb8ffc15e3f562ec21e82f9d0dd"
NAUGHTYTIMES_MIRRORS = [
    f"https://hf-mirror.com/SexGod1979/NaughtyTimes-MiniMax-H3/resolve/{NAUGHTYTIMES_REVISION}",
]
HERETIC_FILENAME = "qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors"
HERETIC_REVISION = "2814607c9e6034e2cf2c76da82f996d179567551"
HERETIC_SIZE = 15_683_129_587
HERETIC_SHA256 = "a166c7bbbe66a22065159e478335fee4a633c4a3e3bb34c8e8ac4cc91bf4996f"
HERETIC_MIRRORS = [
    f"https://hf-mirror.com/sakamakismile/Qwen3-VL-32B-Heretic-MiniMax-H3-NVFP4/resolve/{HERETIC_REVISION}",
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
    prepare_checked_model("loras", NSFW_FILENAME, NSFW_MIRRORS, NSFW_SIZE, NSFW_SHA256)
    prepare_checked_model(
        "loras",
        NAUGHTYTIMES_FILENAME,
        NAUGHTYTIMES_MIRRORS,
        NAUGHTYTIMES_SIZE,
        NAUGHTYTIMES_SHA256,
    )
    prepare_checked_model(
        "text_encoders",
        HERETIC_FILENAME,
        HERETIC_MIRRORS,
        HERETIC_SIZE,
        HERETIC_SHA256,
    )
    print("[H3] 模型准备完成")


def prepare_checked_model(
    directory: str,
    filename: str,
    mirrors: list[str],
    expected_size: int,
    expected_sha256: str,
) -> None:
    target = COMFY_MODELS / directory / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    if _matches_file(target, expected_size, expected_sha256):
        print(f"[H3] 已存在并通过校验，跳过 {target}")
        return
    if target.exists():
        target.unlink()
    download_with_fallback(
        filename,
        target,
        mirrors,
        expected_size=expected_size,
        expected_sha256=expected_sha256,
    )


def download_with_fallback(
    filename: str,
    target: Path,
    mirrors: list[str],
    *,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
) -> None:
    last_error: Exception | None = None
    for base in mirrors:
        url = f"{base}/{filename}"
        for attempt in range(1, 6):
            try:
                download_file(
                    url,
                    target,
                    expected_size=expected_size,
                    expected_sha256=expected_sha256,
                )
                return
            except Exception as exc:
                last_error = exc
                print(
                    f"[H3] 镜像下载失败（第 {attempt}/5 次）：{base} -> {exc}",
                    file=sys.stderr,
                )
                if _is_non_retryable_http_error(exc):
                    break
                if attempt < 5:
                    time.sleep(min(attempt * 2, 8))
    raise RuntimeError(f"所有镜像均下载失败：{filename}") from last_error


def _is_non_retryable_http_error(exc: Exception) -> bool:
    message = str(exc)
    return message.startswith("HTTP 4") and not message.startswith(("HTTP 408", "HTTP 429"))


def download_file(
    url: str,
    target: Path,
    *,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
) -> None:
    part = target.with_suffix(target.suffix + ".part")
    downloaded = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": "MiniMax-H3-local-web/1.0"}
    if downloaded:
        headers["Range"] = f"bytes={downloaded}-"

    print(f"[H3] 下载 {url}")
    with requests.get(url, stream=True, headers=headers, timeout=60, proxies={}) as response:
        if response.status_code == 416:
            _verify_file(part, expected_size, expected_sha256)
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
    _verify_file(part, expected_size, expected_sha256)
    part.replace(target)
    print(f"[H3] 完成 {target}")


def _matches_file(path: Path, expected_size: int, expected_sha256: str) -> bool:
    if not path.is_file() or path.stat().st_size != expected_size:
        return False
    return _sha256(path) == expected_sha256


def _verify_file(path: Path, expected_size: int | None, expected_sha256: str | None) -> None:
    if expected_size is not None and path.stat().st_size != expected_size:
        raise RuntimeError(
            f"文件大小校验失败：期望 {expected_size} bytes，实际 {path.stat().st_size} bytes"
        )
    if expected_sha256 is not None:
        actual = _sha256(path)
        if actual != expected_sha256:
            raise RuntimeError(f"SHA-256 校验失败：期望 {expected_sha256}，实际 {actual}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
