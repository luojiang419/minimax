"""独立标准库下载进程：跨进程去重、断点续传、完整校验与原子安装。"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .external_models import _header
from .process_lock import InterProcessLock
from .workflow_library import WorkflowLibrary, fingerprint, write_state


class DownloadStopped(Exception):
    pass


def enqueue(library, identifiers, directories=None, *, spawn=True):
    directories = directories or {}
    started, blocked = [], []
    with library.transaction() as data:
        definitions = library.definitions(data)
        if not isinstance(identifiers, list) or len(identifiers) > 100:
            raise ValueError("一次最多下载 100 项资源")
        for identifier in dict.fromkeys(identifiers):
            item = definitions.get(identifier)
            if not item:
                raise ValueError("资源不存在：" + str(identifier))
            if library.available(identifier, data):
                continue
            if data["jobs"].get(identifier, {}).get("status") in {
                "queued",
                "downloading",
                "verifying",
            }:
                continue
            manifest = item.get("download")
            if not manifest or not manifest.get("sha256"):
                blocked.append(identifier)
                continue
            record = data["models"].get(identifier, {})
            directory = (
                directories.get(identifier)
                or record.get("directory")
                or data["settings"]["directory"]
            )
            if directory:
                directory = Path(directory).expanduser()
                if not directory.is_absolute():
                    raise ValueError("下载目录必须为服务主机上的完整路径")
                target = directory.resolve() / manifest["filename"]
            else:
                relative = Path(manifest["relative_path"])
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("资源清单中的模型路径无效")
                target = (library.comfy / "models" / relative).resolve()
            old = data["jobs"].get(identifier, {})
            data["jobs"][identifier] = {
                "status": "queued",
                "target": str(target),
                "bytes": old.get("bytes", 0) if old.get("target") == str(target) else 0,
                "percent": 0,
                "speed": 0,
                "error": "",
                "updated": time.time(),
                "restart_required": bool(old.get("restart_required"))
                if old.get("target") == str(target)
                else False,
            }
            data["models"][identifier] = {
                **record,
                "path": str(target),
                "directory": str(target.parent),
                "disabled": True,
            }
            started.append(identifier)
    if started and spawn:
        start_worker(library)
    return {"started": started, "blocked": blocked}


def start_worker(library):
    args = [
        sys.executable,
        "-m",
        "app.model_downloads",
        "--root",
        str(library.root),
        "--comfy",
        str(library.comfy),
    ]
    options = {
        "cwd": library.root,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "env": {**os.environ, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"},
    }
    if os.name == "nt":
        options["creationflags"] = (
            subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        )
    else:
        options["start_new_session"] = True
    subprocess.Popen(args, **options)


def control(library, identifiers, action):
    if action not in {"pause", "resume", "cancel"}:
        raise ValueError("下载操作无效")
    if action == "resume":
        return enqueue(library, identifiers)
    with library.transaction() as data:
        for identifier in identifiers:
            job = data["jobs"].get(identifier)
            if job and job["status"] in {
                "queued",
                "downloading",
                "verifying",
                "paused",
                "failed",
            }:
                job.update(
                    status="paused" if action == "pause" else "canceled", speed=0
                )


def _check(library, identifier, status="downloading"):
    if library.read()["jobs"][identifier]["status"] != status:
        raise DownloadStopped()


def _update(library, identifier, **values):
    with library.transaction() as data:
        job = data["jobs"][identifier]
        if job["status"] not in {"downloading", "verifying"}:
            raise DownloadStopped()
        job.update(values, updated=time.time())


def _digest(path, library, identifier):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(8 * 1024 * 1024):
            _check(library, identifier, "verifying")
            digest.update(chunk)
    return digest.hexdigest()


def download_one(library, identifier):
    target = Path(library.read()["jobs"][identifier]["target"])
    target.parent.mkdir(parents=True, exist_ok=True)
    with InterProcessLock(target.with_name("." + target.name + ".workbench.lock"), 5):
        _download_one(library, identifier)


def _download_one(library, identifier):
    data = library.read()
    item = library.definitions(data)[identifier]
    manifest = item["download"]
    total = int(manifest["size"])
    target = Path(data["jobs"][identifier]["target"])
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name("." + target.name + ".workbench.part")
    owner = partial.with_suffix(".part.json")
    identity = {"sha256": manifest["sha256"], "size": total, "target": str(target)}
    # A final file is never overwritten. Matching existing files are adopted as external references.
    if target.exists() or target.is_symlink():
        _update(
            library, identifier, status="verifying", speed=0, bytes=total, percent=100
        )
        if (
            target.is_symlink()
            or target.stat().st_size != total
            or _digest(target, library, identifier) != manifest["sha256"]
        ):
            raise ValueError(
                "目标文件夹已有不同内容的同名文件，已保留原文件；请选择其他下载位置"
            )
        with library.transaction() as data:
            if data["jobs"][identifier]["status"] != "verifying":
                raise DownloadStopped()
            data["models"][identifier].update(
                **fingerprint(target), disabled=False, owned=False, external=True
            )
            data["jobs"][identifier].update(
                status="completed", percent=100, bytes=total, speed=0
            )
        return
    if partial.exists() or partial.is_symlink():
        if (
            partial.is_symlink()
            or partial.stat().st_nlink > 1
            or not owner.is_file()
            or json.loads(owner.read_text(encoding="utf-8")) != identity
        ):
            raise ValueError(
                "目标目录已有未确认的临时文件，已保留；请选择其他目录或核对该文件"
            )
        if data["jobs"][identifier].get("restart_required"):
            partial.unlink()
    if not partial.exists():
        write_state(owner, identity)
    offset = partial.stat().st_size if partial.exists() else 0
    if offset > total:
        raise ValueError("下载临时文件大小超出资源清单，请取消并检查该目录")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if item.get("source") == "原站" and data["settings"].get("route") == "proxy":
        proxy = data["settings"].get("proxy", "")
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
    pieces = manifest.get("parts") or [manifest]
    piece_start = 0
    bytes_at_start, time_at_start, last_emit = offset, time.monotonic(), 0
    with partial.open("ab") as stream:
        for piece in pieces:
            piece_size = int(piece["size"])
            if offset >= piece_start + piece_size:
                piece_start += piece_size
                continue
            local_offset = offset - piece_start
            last_error = None
            for url in piece["urls"]:
                try:
                    headers = {
                        "User-Agent": "SHIYIN-Workbench-Model-Manager/1",
                        "Accept-Encoding": "identity",
                    }
                    if local_offset:
                        headers["Range"] = f"bytes={local_offset}-"
                    response = opener.open(
                        urllib.request.Request(url, headers=headers), timeout=30
                    )
                    with response:
                        if local_offset:
                            content_range = response.headers.get("Content-Range", "")
                            match = re.fullmatch(
                                r"bytes (\d+)-(\d+)/(\d+)", content_range
                            )
                            if (
                                response.status != 206
                                or not match
                                or int(match[1]) != local_offset
                                or int(match[3]) != piece_size
                            ):
                                raise ValueError(
                                    "下载源不支持有效断点续传；请取消后重新下载，已有临时文件未破坏"
                                )
                        content_type = response.headers.get("Content-Type", "").lower()
                        if (
                            "text/html" in content_type
                            or "application/json" in content_type
                        ):
                            raise ValueError(
                                "下载源返回登录或错误页面，请检查来源与访问权限"
                            )
                        while chunk := response.read(1024 * 1024):
                            _check(library, identifier)
                            if local_offset + len(chunk) > piece_size:
                                raise ValueError("下载内容大小与清单不符")
                            stream.write(chunk)
                            offset += len(chunk)
                            local_offset += len(chunk)
                            now = time.monotonic()
                            if now - last_emit >= 0.5:
                                stream.flush()
                                _update(
                                    library,
                                    identifier,
                                    bytes=offset,
                                    percent=round(offset * 100 / total, 1),
                                    speed=round(
                                        (offset - bytes_at_start)
                                        / max(now - time_at_start, 0.01)
                                    ),
                                )
                                last_emit = now
                    if local_offset != piece_size:
                        raise ValueError("下载连接中断，数据不完整，可点击重试继续")
                    last_error = None
                    break
                except (urllib.error.URLError, OSError) as error:
                    if isinstance(error, OSError) and error.errno in {
                        errno.ENOSPC,
                        errno.EACCES,
                        errno.EROFS,
                        getattr(errno, "EDQUOT", -1),
                    }:
                        raise ValueError(
                            "无法写入下载文件，请检查目标磁盘空间、文件夹权限或磁盘是否只读"
                        ) from error
                    last_error = error
                    if local_offset:
                        break  # Bytes already received must be resumed in a fresh request, not appended from byte zero.
            if last_error:
                raise ValueError(
                    "无法连接下载源，请检查直连 / 代理设置后重试"
                ) from last_error
            piece_start += piece_size
        stream.flush()
        os.fsync(stream.fileno())
    _update(library, identifier, status="verifying", bytes=offset, speed=0, percent=100)
    if offset != total or _digest(partial, library, identifier) != manifest["sha256"]:
        raise ValueError("下载文件完整校验失败；点击重试会重新下载，不安装损坏权重")
    details = partial.stat()
    _header(str(partial), details.st_size, details.st_mtime_ns) if manifest[
        "filename"
    ].endswith(".safetensors") else None
    # Hard-link creation is atomic and refuses a concurrently-created target; it does not overwrite user files.
    with library.transaction() as data:
        if data["jobs"][identifier]["status"] != "verifying":
            raise DownloadStopped()
        if os.name == "nt":
            os.rename(
                partial, target
            )  # Windows rename refuses an existing target, including on exFAT/removable disks.
        else:
            os.link(partial, target)
            partial.unlink()
        owner.unlink(missing_ok=True)
        data["models"][identifier].update(
            **fingerprint(target),
            disabled=False,
            owned=True,
            external=False,
            verified_sha256=manifest["sha256"],
        )
        data["jobs"][identifier].update(
            status="completed", percent=100, bytes=total, speed=0
        )


def worker(library):
    try:
        with InterProcessLock(
            library.root / "outputs/runtime/workflow-download-worker.lock", 0.2
        ):
            # Interrupted processes never leave permanent "downloading" records.
            with library.transaction() as data:
                for job in data["jobs"].values():
                    if job["status"] in {"downloading", "verifying"}:
                        job["status"] = "queued"
            while True:
                with library.transaction() as data:
                    identifier = next(
                        (
                            key
                            for key, job in data["jobs"].items()
                            if job["status"] == "queued"
                        ),
                        None,
                    )
                    if identifier:
                        data["jobs"][identifier].update(
                            status="downloading", speed=0, pid=os.getpid()
                        )
                if identifier is None:
                    return
                try:
                    download_one(library, identifier)
                except DownloadStopped:
                    pass
                except Exception as error:
                    with library.transaction() as data:
                        if data["jobs"][identifier]["status"] in {
                            "downloading",
                            "verifying",
                        }:
                            message = (
                                str(error)
                                if isinstance(error, ValueError)
                                else "下载或安装失败，请检查磁盘空间、权限和下载源"
                            )
                            data["jobs"][identifier].update(
                                status="failed",
                                error=message,
                                speed=0,
                                restart_required="完整校验失败" in message
                                or "不支持有效断点续传" in message,
                            )
    except TimeoutError:
        return  # An existing worker owns the same queue.


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--comfy", type=Path)
    arguments = parser.parse_args()
    worker(WorkflowLibrary(arguments.root, arguments.comfy))
