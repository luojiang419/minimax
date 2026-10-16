"""从本机已验证环境制作版本化 H3 节点与后端兼容包，不包含模型及用户数据。"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "20261017-1"
COMFY_VERSION = "0.33.4"
H3_COMMIT = "2c5b1a1176d9ad0e39f5112b7246b7c5ba2254b0"
PACKAGES = {"comfy-kitchen": "0.2.31", "comfy-aimdo": "0.4.13", "blake3": "1.0.9",
            "simpleeval": "1.0.7", "gguf": "0.19.0"}
EXCLUDED = {".git", ".github", "__pycache__", ".pytest_cache", "tests", "tests-unit", "benchmarks"}
CORE_DIRS = {"comfy", "comfy_api", "comfy_api_nodes", "comfy_execution", "comfy_extras", "comfy_config",
             "app", "api_server", "alembic_db", "blueprints", "middleware", "utils"}


def tree(source: Path, prefix: str) -> dict[str, Path]:
    return {f"{prefix}/{p.relative_to(source).as_posix()}": p for p in source.rglob("*")
            if p.is_file() and not EXCLUDED.intersection(p.relative_to(source).parts)
            and p.suffix not in {".pyc", ".pyo", ".log"}}


def make_archive(output: Path, name: str, files: dict[str, Path], version: str = VERSION, repo: str = "jiangjiang419/minimaxh3") -> dict:
    target = output / name
    if target.exists():
        raise FileExistsError(target)
    hashes = {}
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for relative, path in sorted(files.items()):
            data = path.read_bytes()
            hashes[relative] = hashlib.sha256(data).hexdigest()
            archive.writestr(relative, data)
    result = {"urls": [f"https://modelscope.cn/models/{repo}/resolve/master/h3-deps/{version}/{name}"],
              "size": target.stat().st_size, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "files": hashes}
    print(f"{name}: {len(files)} files, {result['size']} bytes, {result['sha256']}", flush=True)
    return result


def main(output: Path, manifest: Path, version: str = VERSION, repo: str = "jiangjiang419/minimaxh3",
         comfy: Path | None = None, package_site: Path | None = None,
         additional_sites: list[Path] | None = None) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", version) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("依赖版本或魔塔仓库名称非法")
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("必须使用已验证的 Windows x64 Python 3.12 环境")
    comfy = comfy or ROOT / "vendor/ComfyUI"
    plugin = comfy / "custom_nodes/H3-Optimizations"
    if (plugin / ".minimax-commit").read_text(encoding="utf-8-sig").strip() != H3_COMMIT:
        raise RuntimeError("H3 插件版本与固定提交不一致")
    if f'"{COMFY_VERSION}"' not in (comfy / "comfyui_version.py").read_text(encoding="utf-8"):
        raise RuntimeError("ComfyUI 版本与已验证版本不一致")
    nodes = tree(plugin, "custom_nodes/H3-Optimizations")
    gguf = comfy / "custom_nodes/ComfyUI-GGUF"
    if not (gguf / "__init__.py").is_file():
        raise RuntimeError("完整快照缺少 ComfyUI-GGUF")
    nodes.update(tree(gguf, "custom_nodes/ComfyUI-GGUF"))
    nodes.update(tree(ROOT / "third_party/h3-fun-control", "custom_nodes/minimax_clone_depth_control"))
    for name in ("minimax_unbounded_scheduler", "minimax_canvas_loader", "h3_generation_diagnostics"):
        nodes.update(tree(ROOT / "comfy_extensions" / name, f"custom_nodes/{name}"))
    backend = {}
    for directory in CORE_DIRS:
        backend.update(tree(comfy / directory, f"comfy/{directory}"))
    for p in comfy.iterdir():
        if p.is_file() and (p.suffix in {".py", ".toml"} or p.name in {"LICENSE", "README.md", "requirements.txt"}):
            backend[f"comfy/{p.name}"] = p
    site = (package_site or ROOT / ".venv/Lib/site-packages").resolve()
    sites = [site, *(p.resolve() for p in additional_sites or [])]
    for name, package_version in PACKAGES.items():
        candidates = [(d, s) for s in sites for d in metadata.distributions(path=[str(s)])
                      if d.metadata["Name"].lower().replace("_", "-") == name and d.version == package_version]
        if not candidates:
            raise RuntimeError(f"缺少已验证依赖：{name}=={package_version}")
        dist, selected_site = candidates[0]
        for item in dist.files or ():
            source = Path(dist.locate_file(item)).resolve()
            if source.is_file() and source.is_relative_to(selected_site) and "__pycache__" not in source.parts and source.suffix not in {".pyc", ".pyo"}:
                backend[f"python/{source.relative_to(selected_site).as_posix()}"] = source
    output.mkdir(parents=True, exist_ok=True)
    spec = {"schema": 1, "version": version, "comfy_version": COMFY_VERSION,
            "backend_revision": "h3-0.33.4-qwen21.1", "features": ["h3", "qwen-image-2.1"],
            "h3_commit": H3_COMMIT, "python": "3.12", "platform": "win_amd64", "packages": PACKAGES,
            "nodes": make_archive(output, "h3-nodes.zip", nodes, version, repo),
            "backend": make_archive(output, "h3-backend-win-py312.zip", backend, version, repo)}
    manifest.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=ROOT / "scripts/qwen21-dependencies.json")
    parser.add_argument("--version", default=VERSION, help="依赖内容变化时必须使用新的不可覆盖版本")
    parser.add_argument("--repo", default="jiangjiang419/minimaxh3")
    parser.add_argument("--comfy-dir", type=Path, help="已验证的完整公共后端源码目录")
    parser.add_argument("--package-site", type=Path, help="用于兼容覆盖包的已验证 site-packages")
    parser.add_argument("--additional-package-site", type=Path, action="append", help="补充依赖来源，按固定版本选择")
    args = parser.parse_args()
    main(args.output.resolve(), args.manifest.resolve(), args.version, args.repo,
         args.comfy_dir.resolve() if args.comfy_dir else None,
         args.package_site.resolve() if args.package_site else None, args.additional_package_site)
