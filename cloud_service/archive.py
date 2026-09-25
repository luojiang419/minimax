"""Store completed upstream videos in the private object volume."""
from __future__ import annotations

import os
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx

MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024


def archive_video(url: str, job_id: str, object_dir: Path) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("上游视频地址不是有效 HTTPS URL")
    if parsed.hostname.lower() == "localhost":
        raise ValueError("上游视频地址不能指向本机")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("上游视频地址不能指向私有网络")
    UUID(job_id)
    ref = f"videos/{job_id}.mp4"
    target = object_dir / ref
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size >= 12:
        with target.open("rb") as existing:
            if existing.read(12)[4:8] == b"ftyp":
                return ref
    temporary = target.with_suffix(".mp4.part")
    size = 0
    try:
        with httpx.Client(timeout=httpx.Timeout(180, connect=15), follow_redirects=False) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                if response.status_code != 200:
                    raise ValueError("上游视频下载发生重定向")
                with temporary.open("wb") as output:
                    for chunk in response.iter_bytes(1024 * 1024):
                        size += len(chunk)
                        if size > MAX_VIDEO_BYTES:
                            raise ValueError("上游视频超过归档大小上限")
                        output.write(chunk)
        with temporary.open("rb") as saved:
            if size < 12 or saved.read(12)[4:8] != b"ftyp":
                raise ValueError("上游返回内容不是 MP4 视频")
        os.replace(temporary, target)
        return ref
    finally:
        temporary.unlink(missing_ok=True)
