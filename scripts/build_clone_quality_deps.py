"""从已验证的 Windows Python 环境制作 BiRefNet 独立依赖包。"""

from __future__ import annotations

import json
import platform
import sys
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


PACKAGES = {
    "timm": "1.0.27",
    "transformers": "5.14.1",
    "safetensors": "0.8.0",
    "huggingface-hub": "1.26.0",
    "tokenizers": "0.22.2",
    "regex": "2026.7.19",
    "PyYAML": "6.0.3",
    "packaging": "26.2",
    "tqdm": "4.70.0",
    "typer": "0.27.1",
    "requests": "2.34.2",
    "fsspec": "2026.4.0",
    "filelock": "3.29.0",
    "hf-xet": "1.6.0",
    "click": "8.4.2",
    "shellingham": "1.5.4",
    "rich": "15.0.0",
    "markdown-it-py": "4.2.0",
    "mdurl": "0.1.2",
    "colorama": "0.4.6",
    "charset-normalizer": "3.4.9",
    "idna": "3.18",
    "certifi": "2026.7.22",
    "urllib3": "2.7.0",
    "typing-extensions": "4.15.0",
}


def main(target: Path) -> None:
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("依赖包只能从 Windows x64 Python 3.12 环境构建")
    if target.exists():
        raise FileExistsError(f"目标文件已存在，请使用新路径：{target}")
    site = Path(__file__).resolve().parents[1] / ".venv/Lib/site-packages"
    if not site.is_dir():
        raise FileNotFoundError(f"未找到项目依赖目录：{site}")
    files: dict[str, Path] = {}
    for name, version in PACKAGES.items():
        dist = metadata.distribution(name)
        if dist.version != version:
            raise RuntimeError(f"{name} 版本应为 {version}，实际 {dist.version}")
        for item in dist.files or ():
            source = Path(dist.locate_file(item)).resolve()
            if not source.is_file() or source.suffix in {".pyc", ".pyo"}:
                continue
            try:
                relative = source.relative_to(site).as_posix()
            except ValueError:
                continue
            if "__pycache__" in source.parts:
                continue
            files[relative] = source
    if not files:
        raise RuntimeError("依赖包为空")
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("quality-deps.json", json.dumps({"schema": 1, "python": "3.12", "platform": "win_amd64", "packages": PACKAGES}, sort_keys=True))
        for relative, source in sorted(files.items()):
            archive.write(source, relative)
    print(f"已生成 {target}，包含 {len(files)} 个文件，{target.stat().st_size} 字节")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("用法：python scripts/build_clone_quality_deps.py <新 ZIP 路径>")
    main(Path(sys.argv[1]).resolve())
