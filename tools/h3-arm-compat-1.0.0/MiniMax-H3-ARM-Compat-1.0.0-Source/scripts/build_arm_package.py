"""构建 MiniMax H3 ARM 兼容修复包（安装包 + 源码包）。

安装包：MiniMax-H3-ARM-Compat-<ver>-Setup.exe，内嵌补丁载荷，双击即修复并验证。
源码包：MiniMax-H3-ARM-Compat-<ver>-Source.zip，含补丁后的完整文件、清单、
        打补丁/修复工具与构建脚本，可按 PATCH.md 重新构建。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

NAME = "MiniMax-H3-ARM-Compat"
VERSION = "1.0.0"
TOOL_DIR = Path(__file__).resolve().parent
FILES = [
    "app/arm_compat.py",
    "app/python_runtime.py",
    "app/comfy_client.py",
    "app/config.py",
    "app/h3_dependencies.py",
    "app/h3_memory.py",
    "app/service_endpoints.py",
    "app/clone_depth_runtime.py",
    "app/image_background_runtime.py",
    "app/workflow_dependencies.py",
    "comfy_extensions/minimax_arm_compat/__init__.py",
    "scripts/validate_h3_minimal_generation.py",
]
PAYLOAD_README = """MiniMax H3 ARM 兼容修复包 {version}

双击安装包即可修复当前机器上的工作台环境；也可手动执行：
  powershell -ExecutionPolicy Bypass -File tools\\repair.ps1 -Check
  powershell -ExecutionPolicy Bypass -File tools\\repair.ps1 -VerifyOnly
  powershell -ExecutionPolicy Bypass -File tools\\repair.ps1 -Rollback "<备份目录>"

修复流程：停止旧服务 → 清理残留 → 备份并写入补丁 → 补齐 gguf →
启动服务 → 最小生成验证（最多 {attempts} 次，失败自动重启后端）。
报告写在 <安装目录>\\outputs\\arm-compat\\ 下。
"""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def app_version(root: Path) -> str:
    try:
        return (root / "config/service-upgrade-version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write_zip(source_dir: Path, target: Path, top_level: str = "") -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(source_dir.rglob("*")):
            if not path.is_file():
                continue
            name = path.relative_to(source_dir).as_posix()
            if top_level:
                name = f"{top_level}/{name}"
            archive.write(path, name)


def compile_setup(csc: Path, cs_file: Path, payload_zip: Path, output: Path) -> bool:
    if not csc.is_file():
        return False
    command = [
        str(csc), "/nologo", "/target:exe", "/platform:anycpu",
        f"/out:{output}",
        f"/resource:{payload_zip},payload.zip",
        "/r:System.IO.Compression.dll",
        "/r:System.IO.Compression.FileSystem.dll",
        str(cs_file),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stdout)
        print(result.stderr)
        return False
    return output.is_file()


def build(root: Path, output_dir: Path, skip_exe: bool) -> int:
    missing = [name for name in FILES if not (root / name).is_file()]
    if missing:
        print("缺少补丁文件：" + ", ".join(missing))
        return 1
    version = app_version(root)
    if not version:
        print("无法读取安装版本 config/service-upgrade-version.txt")
        return 1

    output_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="h3-arm-compat-build-"))
    try:
        payload = staging / "payload"
        entries = []
        for name in FILES:
            source = root / name
            target = payload / "files" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            data = target.read_bytes()
            entries.append({"path": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
        manifest = {
            "schema": 1,
            "name": NAME,
            "version": VERSION,
            "app_version": version,
            "host": "windows-arm64",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "files": entries,
        }
        (payload / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (payload / "README.txt").write_text(PAYLOAD_README.format(version=VERSION, attempts=3), encoding="utf-8")
        tools = payload / "tools"
        tools.mkdir(parents=True)
        shutil.copy2(TOOL_DIR / "apply_arm_compat.py", tools / "apply_arm_compat.py")
        shutil.copy2(TOOL_DIR / "repair.ps1", tools / "repair.ps1")

        payload_zip = staging / "payload.zip"
        write_zip(payload, payload_zip)

        exe_name = f"{NAME}-{VERSION}-Setup.exe"
        exe_path = output_dir / exe_name
        csc = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        exe_built = False if skip_exe else compile_setup(csc, TOOL_DIR / "launcher/Setup.cs", payload_zip, exe_path)
        if not exe_built:
            print("未生成单文件安装程序，改为发布载荷压缩包与启动脚本")
            shutil.copy2(payload_zip, output_dir / f"{NAME}-{VERSION}-Payload.zip")
            launcher = output_dir / f"{NAME}-{VERSION}-Install.cmd"
            launcher.write_text(
                "@echo off\r\n"
                "powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "
                "\"$t=Join-Path $env:TEMP ('h3-arm-compat-'+[guid]::NewGuid().ToString('N'));"
                "New-Item -ItemType Directory -Force $t | Out-Null;"
                "Expand-Archive -LiteralPath '%~dp0{payload}' -DestinationPath $t -Force;"
                "& powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File (Join-Path $t 'tools\\repair.ps1')\"\r\n"
                "pause\r\n".format(payload=f"{NAME}-{VERSION}-Payload.zip"),
                encoding="utf-8",
            )

        source_dir = staging / "source"
        source_dir.mkdir()
        for name in ("README.md", "PATCH.md"):
            shutil.copy2(TOOL_DIR / name, source_dir / name)
        (source_dir / "launcher").mkdir()
        shutil.copy2(TOOL_DIR / "launcher/Setup.cs", source_dir / "launcher" / "Setup.cs")
        (source_dir / "scripts").mkdir()
        shutil.copytree(payload / "files", source_dir / "files")
        shutil.copytree(tools, source_dir / "tools")
        (source_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        shutil.copy2(TOOL_DIR / "build_arm_package.py", source_dir / "scripts" / "build_arm_package.py")
        shutil.copy2(TOOL_DIR / "repair.ps1", source_dir / "tools" / "repair.ps1")
        source_zip = output_dir / f"{NAME}-{VERSION}-Source.zip"
        write_zip(source_dir, source_zip, top_level=f"{NAME}-{VERSION}-Source")

        shutil.copy2(TOOL_DIR / "README.md", output_dir / "README.md")
        artifacts = [path for path in (exe_path, output_dir / f"{NAME}-{VERSION}-Payload.zip",
                                      source_zip, output_dir / "README.md") if path.is_file()]
        lines = [f"{sha256(path)}  {path.name}" for path in artifacts]
        (output_dir / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

        print(json.dumps({
            "version": VERSION,
            "app_version": version,
            "output": str(output_dir),
            "artifacts": [{"name": path.name, "bytes": path.stat().st_size} for path in artifacts],
        }, ensure_ascii=False, indent=2))
        return 0
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=TOOL_DIR.parents[1])
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--skip-exe", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    output = (args.out or root / "dist" / f"h3-arm-compat-{VERSION}").resolve()
    return build(root, output, args.skip_exe)


if __name__ == "__main__":
    sys.exit(main())
