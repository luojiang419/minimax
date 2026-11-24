"""发布独立 RTX 助手运行时，确认匿名下载后才允许应用更新上线。"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import assistant_gpu_runtime as gpu  # noqa: E402

UPSTREAM_LICENSE = "https://raw.githubusercontent.com/ggml-org/llama.cpp/7e960f40f/LICENSE"
LICENSE = {"filename": "LICENSE-llama.cpp",
           "sha256": "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d",
           "source": UPSTREAM_LICENSE}


def manifest():
    return (json.dumps({
        "schema": 1, "version": gpu.VERSION, "platform": "windows-x64", "backend": "vulkan",
        "asset": {key: gpu.ASSET[key] for key in ("filename", "size", "sha256", "urls")},
        "license": LICENSE,
    }, indent=2) + "\n").encode("utf-8")


def digest_stream(stream):
    size = 0
    checksum = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        size += len(block)
        checksum.update(block)
    return size, checksum.hexdigest()


def public_digest(url):
    request = urllib.request.Request(url, headers={"User-Agent": "MiniMax-Assistant-Dependency-Verification"})
    try:
        with urllib.request.urlopen(request, timeout=40) as stream:
            return digest_stream(stream)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def verify_or_upload(name, expected, path=None):
    url = f"{gpu.PUBLIC_BASE}/{name}"
    found = public_digest(url)
    if found is not None and found != expected:
        raise ValueError(f"魔塔已存在不同内容，不覆盖版本目录：{name}")
    if found is None:
        if path is None:
            raise ValueError(f"魔塔依赖尚未公开：{name}")
        subprocess.run(["modelscope", "upload", gpu.REPO, str(path), f"{gpu.REMOTE_DIR}/{name}",
                        "--repo-type", "model", "--commit-message", f"release: assistant GPU runtime {gpu.VERSION}",
                        "--endpoint", "https://modelscope.cn"], check=True)
        for attempt in range(6):
            found = public_digest(url)
            if found is not None:
                break
            time.sleep(min(2 + attempt, 6))
        if found != expected:
            raise ValueError(f"公开下载的文件大小或 SHA-256 不匹配：{name}")
    return {"url": url, "size": expected[0], "sha256": expected[1], "verified": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish-from", type=Path, help="包含上游 ZIP 和固定版本许可证的目录")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = manifest()
    license_path = manifest_path = asset_path = None
    if args.publish_from:
        asset_path = args.publish_from / gpu.FILENAME
        with asset_path.open("rb") as stream:
            if digest_stream(stream) != (gpu.ASSET["size"], gpu.ASSET["sha256"]):
                raise ValueError("llama.cpp 上游 ZIP 哈希或大小不符")
        license_path = args.publish_from / LICENSE["filename"]
        if hashlib.sha256(license_path.read_bytes()).hexdigest() != LICENSE["sha256"]:
            raise ValueError("llama.cpp 许可证与固定上游版本不符")
        manifest_path = args.publish_from / "manifest.json"
        manifest_path.write_bytes(data)
    license_hash = LICENSE["sha256"]
    license_url = f"{gpu.PUBLIC_BASE}/{LICENSE['filename']}"
    license_info = public_digest(license_url) if license_path is None else (license_path.stat().st_size, license_hash)
    if license_info is None or license_info[1] != license_hash:
        raise ValueError("无法确认固定版本的公开许可证")
    reports = [
        verify_or_upload(gpu.FILENAME, (gpu.ASSET["size"], gpu.ASSET["sha256"]), asset_path),
        verify_or_upload(LICENSE["filename"], license_info, license_path),
        verify_or_upload("manifest.json", (len(data), hashlib.sha256(data).hexdigest()), manifest_path),
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"version": gpu.VERSION, "files": reports, "verified": True}, indent=2) + "\n",
                           encoding="utf-8")
    print(f"RTX GPU 推理组件公开校验通过：{gpu.VERSION}")


if __name__ == "__main__":
    main()
