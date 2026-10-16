"""核查魔塔模型元数据和匿名 Range 下载；仅按显式参数上传缺失的固定路径。"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def remote_files(repo: str, revision: str = "master") -> list[dict]:
    url = f"https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision={revision}&Recursive=true"
    with urllib.request.urlopen(url, timeout=60) as response:
        data = json.load(response)
    if not data.get("Success", True):
        raise ValueError(f"魔塔文件列表查询失败：{repo}")
    return data["Data"]["Files"] or []


def check(spec: dict) -> dict:
    url = spec["urls"][0]
    parts = urllib.parse.urlsplit(url).path.split("/")
    repo, revision, path = "/".join(parts[2:4]), parts[5], "/".join(parts[6:])
    files = remote_files(repo, revision)
    asset = next((f for f in files if f["Path"] == path and f["Type"] == "blob"), None)
    if asset is None:
        return {"url": url, "available": False}
    if asset["Size"] != spec["size"] or asset["Sha256"] != spec["sha256"]:
        raise ValueError(f"魔塔已有不同内容，禁止覆盖：{url}")
    request = urllib.request.Request(url, headers={"Range": "bytes=0-1048575", "User-Agent": "MiniMax-H3-model-check/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        block = response.read(1048576)
        if response.status != 206 or response.headers.get("Content-Range") != f"bytes 0-1048575/{spec['size']}" or len(block) != 1048576:
            raise ValueError(f"公开 Range 下载校验失败：{url}")
    return {"url": url, "available": True, "metadata_sha256": asset["Sha256"],
            "size": asset["Size"], "anonymous_range": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish-missing", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--upload-workers", type=int, choices=range(1, 9), default=6)
    args = parser.parse_args()
    manifest = json.loads((ROOT / "scripts/qwen21-models.json").read_text(encoding="utf-8"))
    results = []
    if args.publish_missing:
        repo = "jiangjiang419/minimaxh3"
        remote = {x["Path"]: x for x in remote_files(repo)}
        for name in ("LICENSE", "NOTICE"):
            source = ROOT / "third_party/qwen-image21" / name
            path = f"image-models/{manifest['version']}/{name}"
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            existing = remote.get(path)
            if existing and existing["Sha256"] != digest:
                raise ValueError(f"禁止覆盖已存在的不同许可文件：{path}")
            if not existing:
                subprocess.run(["modelscope", "upload", repo, str(source), path, "--repo-type", "model",
                                "--commit-message", "docs: retain Qwen research license and attribution",
                                "--endpoint", "https://modelscope.cn"], check=True)
    for relative, spec in manifest["models"].items():
        assets = spec.get("parts") or [spec]
        checked = [check(asset) for asset in assets]
        result = {"available": all(a["available"] for a in checked), "assets": checked}
        if not result["available"] and args.publish_missing:
            prefix = "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/"
            if not all(asset["urls"][0].startswith(prefix) for asset in assets):
                raise ValueError("只允许向已配置的本项目魔塔仓库补齐缺失文件")
            source = ROOT / "vendor/ComfyUI/models" / relative
            with source.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if source.stat().st_size != spec["size"] or digest != spec["sha256"]:
                raise ValueError(f"本地模型不符：{source}")
            if spec.get("parts"):
                folder = ROOT / "release/qwen21-model-parts"
                for asset in assets:
                    part = folder / asset["name"]
                    with part.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    if part.stat().st_size != asset["size"] or digest != asset["sha256"]:
                        raise ValueError(f"模型分卷校验失败：{part}")
                source = folder
                destination = f"image-models/{manifest['version']}"
                extra = ["--include", "*.part*", "--max-workers", str(args.upload_workers)]
            else:
                destination = spec["urls"][0][len(prefix):]
                extra = []
            subprocess.run(["modelscope", "upload", "jiangjiang419/minimaxh3", str(source), destination,
                            "--repo-type", "model", "--commit-message", "feat: provide verified Qwen 2.1 image model",
                            "--endpoint", "https://modelscope.cn", *extra], check=True)
            checked = [check(asset) for asset in assets]
            result = {"available": all(a["available"] for a in checked), "assets": checked}
        results.append({"model": relative, **result})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    if not all(r["available"] for r in results):
        raise SystemExit("魔塔缺少模型，尚不能对外发布自动补齐能力")
    recipe_path = f"image-models/{manifest['version']}/manifest.json"
    recipe_url = "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/" + recipe_path
    try:
        with urllib.request.urlopen(recipe_url, timeout=30) as response:
            remote_recipe = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        remote_recipe = None
    if remote_recipe is not None and remote_recipe != manifest:
        raise ValueError("魔塔同版本模型清单已存在不同内容，禁止覆盖")
    if remote_recipe is None:
        if not args.publish_missing:
            raise SystemExit("魔塔模型合并清单尚未发布")
        subprocess.run(["modelscope", "upload", "jiangjiang419/minimaxh3",
                        str(ROOT / "scripts/qwen21-models.json"), recipe_path, "--repo-type", "model",
                        "--commit-message", "docs: record verified Qwen image model parts",
                        "--endpoint", "https://modelscope.cn"], check=True)
        with urllib.request.urlopen(recipe_url, timeout=30) as response:
            if json.load(response) != manifest:
                raise ValueError("魔塔模型清单公开回读不一致")
    print("全部模型与合并清单公开校验通过：" + recipe_url, flush=True)


if __name__ == "__main__":
    main()
