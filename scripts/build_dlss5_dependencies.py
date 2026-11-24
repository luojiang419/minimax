"""从已校验的上游 ZIP 生成可独立发布的 DLSS 5 运行时包。"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

from app.dlss5_runtime import LICENSE_FILES, MANIFEST, _archive_member


ROOT = Path(__file__).resolve().parents[1]


def fingerprint(path: Path) -> dict:
    with path.open("rb") as stream:
        return {"size": path.stat().st_size, "sha256": hashlib.file_digest(stream, "sha256").hexdigest()}


def file_spec(path: Path, base: str) -> dict:
    return {"filename": path.name, **fingerprint(path), "urls": [base + path.name]}


def add(bundle: zipfile.ZipFile, name: str, source) -> None:
    item = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    item.compress_type = zipfile.ZIP_DEFLATED
    with bundle.open(item, "w") as destination:
        shutil.copyfileobj(source, destination, length=1024 * 1024)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--notices", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repo", default="jiangjiang419/minimaxh3")
    args = parser.parse_args()
    path = ROOT / MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    upstream = manifest.get("upstream_archive")
    if upstream is None:
        spec = manifest["archive"]
        upstream = {"size": spec["size"], "sha256": spec["sha256"], "url": spec["urls"][0]}
    if fingerprint(args.upstream) != {key: upstream[key] for key in ("size", "sha256")}:
        raise ValueError("DLSS 5 上游发布包不匹配")
    args.output.mkdir(parents=True, exist_ok=True)
    src = args.output / "FFmpeg-bf1b838f2a-source.tar.gz"
    base = f"https://modelscope.cn/models/{args.repo}/resolve/master/dlss5-deps/{manifest['version']}/"
    archive = args.output / "dlss5-v3.0-win-x64.zip"
    source_asset = file_spec(src, base)
    with zipfile.ZipFile(args.upstream) as release, zipfile.ZipFile(archive, "x") as bundle:
        for name, spec in manifest["files"].items():
            member = _archive_member(name)
            with release.open(member) as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != spec["sha256"]:
                    raise ValueError(f"上游组件 SHA-256 不匹配：{name}")
            with release.open(member) as source:
                add(bundle, member, source)
        with release.open("bin/ffmpeg/LICENSE") as source:
            add(bundle, "licenses/FFmpeg-GPL.txt", source)
        with release.open("bin/ffmpeg/README.txt") as source:
            add(bundle, "licenses/FFmpeg-build-readme.txt", source)
        for name in LICENSE_FILES:
            if name.startswith("FFmpeg-"):
                continue
            with (args.notices / name).open("rb") as source:
                add(bundle, f"licenses/{name}", source)
    manifest.update(distribution="modelscope", archive=file_spec(archive, base),
                    upstream_archive=upstream, source_assets={"ffmpeg": source_asset})
    content = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    (args.output / "manifest.json").write_bytes(content.encode())
    path.write_bytes(content.encode())
    print(f"已生成 {archive.name} · {manifest['archive']['size']} 字节 · {manifest['archive']['sha256']}")


if __name__ == "__main__":
    main()
