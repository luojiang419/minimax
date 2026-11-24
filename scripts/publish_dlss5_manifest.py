"""按不可覆盖的版本目录发布并匿名校验 DLSS 5 依赖。"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.dlss5_runtime import MANIFEST, load_manifest
from scripts.build_dlss5_dependencies import fingerprint
from scripts.verify_workflow_resources import verify_asset_range


def public_files(client: requests.Session, repo: str) -> dict:
    response = client.get(f"https://modelscope.cn/api/v1/models/{repo}/repo/files",
                          params={"Revision": "master", "Recursive": "True"}, timeout=(15, 45))
    response.raise_for_status()
    result = response.json()
    if not result.get("Success"):
        raise ValueError("魔塔 DLSS 5 依赖目录读取失败")
    return {item["Path"]: item for item in result["Data"]["Files"] or []}


def upload(repo: str, local: Path, remote: str) -> None:
    subprocess.run(["modelscope", "upload", repo, str(local), remote, "--repo-type", "model",
                    "--commit-message", f"release: publish {local.name}",
                    "--endpoint", "https://modelscope.cn"], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--bundle-dir", type=Path)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    path = ROOT / MANIFEST
    manifest = load_manifest(ROOT)
    directory = f"dlss5-deps/{manifest['version']}/"
    base = f"https://modelscope.cn/models/{args.repo}/resolve/master/"
    bundle_dir = args.bundle_dir or ROOT / "release" / directory
    assets = [manifest["archive"], *manifest["source_assets"].values()]
    data = path.read_bytes()
    manifest_sha256 = hashlib.sha256(data).hexdigest()
    manifest_url = base + directory + "manifest.json"
    with requests.Session() as client:
        client.trust_env = False
        files = public_files(client, args.repo)
        check = files.get(directory + "manifest.json")
        if check is not None and check.get("Sha256") != manifest_sha256:
            raise ValueError("魔塔 DLSS 5 清单版本已存在，不能覆盖")
        for spec in assets:
            filename = spec["filename"]
            remote = directory + filename
            if spec["urls"] != [base + remote]:
                raise ValueError(f"DLSS 5 清单来源与发布目录不匹配：{filename}")
            if remote not in files and args.publish:
                local = bundle_dir / filename
                if fingerprint(local) != {key: spec[key] for key in ("size", "sha256")}:
                    raise ValueError(f"DLSS 5 本地待上传依赖校验失败：{filename}")
                upload(args.repo, local, remote)
                files = public_files(client, args.repo)
            entry = files.get(remote)
            if not entry or entry.get("Size") != spec["size"] or entry.get("Sha256") != spec["sha256"]:
                raise ValueError(f"魔塔 DLSS 5 依赖缺失或大小/SHA-256 不匹配：{filename}")
            verify_asset_range({**spec, "url": base + remote, "id": remote})
        if check is None and args.publish:
            upload(args.repo, path, directory + "manifest.json")
        response = client.get(manifest_url, timeout=(15, 45), headers={"Cache-Control": "no-cache"})
        response.raise_for_status()
        if response.content != data:
            raise ValueError("魔塔 DLSS 5 清单未通过匿名回下载校验")
    evidence = {"version": manifest["version"], "manifest_url": manifest_url,
                "manifest_sha256": manifest_sha256, "public_manifest_verified": True, "assets": assets}
    args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"DLSS 5 魔塔依赖已匿名核验：{len(assets)} 个文件及完整清单")


if __name__ == "__main__":
    main()
