"""校验 DLSS 5 上游下载，并发布可复核的魔塔依赖清单。"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from app.dlss5_runtime import MANIFEST, load_manifest


ROOT = Path(__file__).resolve().parents[1]


def verify_archive(spec: dict) -> str:
    for url in spec["urls"]:
        request = urllib.request.Request(url, headers={"Range": "bytes=0-3", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=45) as response:
            if response.status == 206:
                expected_range = f"bytes 0-3/{spec['size']}"
                size_matches = response.headers.get("Content-Range") == expected_range
            else:
                size_matches = response.status == 200 and response.headers.get("Content-Length") == str(spec["size"])
            if not size_matches or response.read(4) != b"PK\x03\x04":
                raise ValueError(f"DLSS 5 上游发布包大小或格式不符：{url}")
    return spec["urls"][0]


def public_bytes(url: str) -> bytes | None:
    request = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    path = ROOT / MANIFEST
    manifest = load_manifest(ROOT)
    source = verify_archive(manifest["archive"])
    relative = f"dlss5-deps/{manifest['version']}/manifest.json"
    public_url = f"https://modelscope.cn/models/{args.repo}/resolve/master/{relative}"
    local = path.read_bytes()
    remote = public_bytes(public_url)
    if remote is not None and local != remote:
        raise ValueError("该版本的魔塔 DLSS 5 清单已有不同内容，请使用新版本路径")
    if remote is None and args.publish:
        subprocess.run(["modelscope", "upload", args.repo, str(path), relative, "--repo-type", "model",
                        "--commit-message", "release: publish DLSS 5 dependency manifest",
                        "--endpoint", "https://modelscope.cn"], check=True)
        if public_bytes(public_url) != local:
            raise ValueError("魔塔 DLSS 5 清单未通过匿名回下载校验")
        remote = local
    evidence = {"version": manifest["version"], "manifest_url": public_url,
                "manifest_sha256": hashlib.sha256(local).hexdigest(), "public_manifest_verified": remote == local,
                "archive_source": source, "archive": manifest["archive"], "distribution": manifest["distribution"]}
    args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"DLSS 5 上游下载可用 · 魔塔清单{'已匿名核验' if remote == local else '待发布'}")


if __name__ == "__main__":
    main()
