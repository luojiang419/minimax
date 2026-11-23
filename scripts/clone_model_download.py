"""克隆模型的国内多源测速、断点续传与校验工具。"""

from __future__ import annotations

import hashlib
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

USER_AGENT = "MiniMax-H3-clone-installer/1.0"
PROBE_BYTES = 1024 * 1024


def ranked_urls(urls: list[str]) -> list[str]:
    """用首段 Range 请求测速，按可用速度从快到慢返回来源。"""

    def probe(url: str) -> tuple[float, str]:
        request = urllib.request.Request(
            url,
            headers={"Range": f"bytes=0-{PROBE_BYTES - 1}", "User-Agent": USER_AGENT},
        )
        started = time.monotonic()
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(PROBE_BYTES)
            if response.status != 206 or len(data) != PROBE_BYTES:
                raise ValueError(f"测速响应不支持 Range：HTTP {response.status}")
        return time.monotonic() - started, url

    failures: list[str] = []
    successes: list[tuple[float, str]] = []
    with ThreadPoolExecutor(max_workers=min(3, len(urls))) as pool:
        futures = {pool.submit(probe, url): url for url in urls}
        for future, url in futures.items():
            try:
                elapsed, result = future.result()
                successes.append((elapsed, result))
                print(f"[clone] 测速 {url}: {PROBE_BYTES / elapsed / 1024 / 1024:.1f} MiB/s", flush=True)
            except Exception as error:
                failures.append(f"{url}: {error}")
                print(f"[clone] 测速失败 {url}: {error}", flush=True)
    if not successes:
        raise RuntimeError("所有下载源测速失败：" + " | ".join(failures))
    ranked = [url for _, url in sorted(successes)]
    print(f"[clone] 已选择最快下载源：{ranked[0]}", flush=True)
    return ranked


def fastest_url(urls: list[str]) -> str:
    return ranked_urls(urls)[0]


def download_file(urls: list[str], target: Path, expected_size: int, expected_sha256: str) -> Path:
    """从最快来源续传下载；下载后严格校验大小和 SHA-256。"""

    target.parent.mkdir(parents=True, exist_ok=True)
    if _matches(target, expected_size, expected_sha256):
        print(f"[clone] 已存在并通过校验：{target.name}", flush=True)
        return target
    target.unlink(missing_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    errors: list[str] = []
    for source in ranked_urls(urls):
        downloaded = part.stat().st_size if part.exists() else 0
        request = urllib.request.Request(source, headers={"User-Agent": USER_AGENT})
        if downloaded:
            request.add_header("Range", f"bytes={downloaded}-")
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                if downloaded and response.status != 206:
                    downloaded = 0
                    part.unlink(missing_ok=True)
                mode = "ab" if downloaded else "wb"
                with part.open(mode) as output:
                    while data := response.read(4 * 1024 * 1024):
                        output.write(data)
                        downloaded += len(data)
                        if downloaded % (256 * 1024 * 1024) < len(data):
                            rate = downloaded / max(time.monotonic() - started, 0.1) / 1024 / 1024
                            print(f"[clone] {target.name}: {downloaded / 1024 / 1024:.0f} MiB, {rate:.1f} MiB/s", flush=True)
            break
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            errors.append(f"{source}: {error}")
            print(f"[clone] 下载源失败，切换下一源：{error}", flush=True)
    else:
        raise RuntimeError(f"下载中断，已保留 {part.name} 供续传：" + " | ".join(errors))
    if not _matches(part, expected_size, expected_sha256):
        raise ValueError(f"模型校验失败：{target.name}")
    part.replace(target)
    print(f"[clone] 下载并校验完成：{target.name}", flush=True)
    return target


def _matches(path: Path, expected_size: int, expected_sha256: str) -> bool:
    if not path.is_file() or path.stat().st_size != expected_size:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == expected_sha256
