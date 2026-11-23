"""使用安装器自身的控件和 SVG 播放器生成界面状态与动画帧，不捕获用户桌面。"""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).parent / "launcher"


def render(manifest: Path, output: Path):
    output.mkdir(parents=True, exist_ok=True)
    exe = output / "Preview.exe"
    command = ["C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe", "/nologo", "/target:exe",
               "/platform:x64", "/define:PREVIEW", "/main:MiniMaxBootstrap.TestHarness", "/out:" + str(exe)]
    command += ["/reference:" + name + ".dll" for name in (
        "System.Windows.Forms", "System.Drawing", "System.Web.Extensions", "System.Management",
        "Microsoft.CSharp", "System.Xml.Linq", "Accessibility")]
    command += ["/resource:" + str(file) + "," + name for file, name in (
        (manifest, "launcher.json"), (SOURCE / "repair_environment.py", "repair_environment.py"),
        (SOURCE / "assets/creation-flow.svg", "creation-flow.svg"), (SOURCE / "assets/disk-local.png", "disk-local.png"),
        (SOURCE / "assets/celebration.svg", "celebration.svg"),
        (ROOT / "desktop-workbench/src-tauri/icons/128x128.png", "brand.png"))]
    command += [str(SOURCE / name) for name in (
        "Engine.cs", "Program.cs", "LauncherForm.cs", "FeatureDialog.cs", "StudioControls.cs", "SvgMotion.cs", "TestHarness.cs")]
    subprocess.run(command, check=True, capture_output=True)
    result = subprocess.run([str(exe), "gallery", str(output)], capture_output=True, check=True, timeout=60)
    print(result.stdout.decode("utf-8", errors="replace"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render(args.manifest.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
