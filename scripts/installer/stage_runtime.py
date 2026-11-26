"""Prepare a relocatable offline payload; never copy user inputs or outputs."""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import shutil
import subprocess
import sys
from pathlib import Path

if __package__:
    from .check_h3_release import BACKGROUND_FILES, validate_source
else:
    from check_h3_release import BACKGROUND_FILES, validate_source

ROOT = Path(__file__).resolve().parents[2]
EXCLUDED = {".git", ".github", "__pycache__", ".pytest_cache", ".cache", ".env",
            "direct_url.json", "node_modules"}


def ignore(directory: str, names: list[str]) -> list[str]:
    return [name for name in names if name in EXCLUDED or name.endswith((".pyc", ".pyo", ".log"))
            or name.startswith(".env.")]


def copy_tree(source: Path, target: Path) -> None:
    shutil.copytree(source, target, dirs_exist_ok=True, ignore=ignore)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=Path, default=ROOT / ".tmp" / "installer-stage")
    parser.add_argument("--omit-control-model", action="store_true", help="运行时包不预置 H3 结构控制权重")
    parser.add_argument("--omit-aux-models", action="store_true", help="辅助运行时不预置深度/Qwen/超分权重，首次使用时按需补齐")
    args = parser.parse_args()
    subprocess.run([sys.executable,str(ROOT / 'scripts/sync_browser_workbench.py')],check=True)
    validate_source(ROOT)
    stage = args.stage.resolve()
    if stage.exists():
        raise SystemExit(f"Use a new staging directory to avoid stale payloads: {stage}")
    stage.mkdir(parents=True)
    for name in ("app", "web", "workflows", "comfy_extensions"):
        copy_tree(ROOT / name, stage / name)
    for relative in BACKGROUND_FILES:
        destination = stage / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, destination)
    copy_tree(ROOT / 'tools/clone_depth', stage / 'tools/clone_depth')
    copy_tree(ROOT / 'third_party/video-depth-anything', stage / 'third_party/video-depth-anything')
    copy_tree(ROOT / 'third_party/h3-fun-control', stage / 'third_party/h3-fun-control')
    copy_tree(ROOT / 'third_party/qwen-image21', stage / 'third_party/qwen-image21')
    if not args.omit_aux_models:
        for name in ('models/clone', 'vendor/clone-llama'):
            if (ROOT / name).is_dir():
                copy_tree(ROOT / name, stage / name)
    (stage / "scripts").mkdir()
    shutil.copy2(ROOT / 'scripts/install_dlss5_runtime.py', stage / 'scripts/install_dlss5_runtime.py')
    shutil.copy2(ROOT / 'scripts/dlss5-runtime.json', stage / 'scripts/dlss5-runtime.json')
    for name in ('configure_hardware.ps1', 'h3-arm-compat.json', 'validate_h3_minimal_generation.py', 'clone_model_download.py', 'setup_clone_runtime.py', 'setup_clone_control.py', 'download_clone_reference_model.py', 'clone-models.json', 'clone-depth-runtime.json', 'h3-dependencies.json', 'h3-models.json', 'qwen21-models.json', 'qwen21-dependencies.json', 'workflow-model-catalog.json'):
        shutil.copy2(ROOT / 'scripts' / name, stage / 'scripts' / name)
    shutil.copy2(ROOT / 'requirements-clone.txt', stage / 'requirements-clone.txt')
    shutil.copy2(ROOT / "scripts/start_web.ps1", stage / "scripts/start_web.ps1")
    shutil.copy2(ROOT / "scripts/installer/check_install.py", stage / "scripts/check_install.py")
    for name in ("README.md", "requirements.txt"):
        shutil.copy2(ROOT / name, stage / name)
    shutil.copy2(ROOT / "scripts/installer/使用说明.txt", stage / "使用说明.txt")
    shutil.copy2(ROOT / "scripts/installer/THIRD_PARTY_NOTICES.md", stage / "THIRD_PARTY_NOTICES.md")
    comfy = ROOT / "vendor/ComfyUI"
    target = stage / "vendor/ComfyUI"
    target.mkdir(parents=True)
    control_model = comfy / 'models/controlnet/minimax_h3_fun_controlnet_union_pruned_bf16.safetensors'
    if control_model.is_file() and not args.omit_control_model:
        (target / 'models/controlnet').mkdir(parents=True)
        shutil.copy2(control_model, target / 'models/controlnet' / control_model.name)
    omitted = EXCLUDED | {"input", "output", "user", "temp", "models", "tests", "tests-unit", ".ci"}
    for path in comfy.iterdir():
        if path.name in omitted or path.name.startswith(".env"):
            continue
        if path.is_dir():
            copy_tree(path, target / path.name)
        elif path.suffix not in (".pyc", ".log"):
            shutil.copy2(path, target / path.name)
    # The complete base interpreter relocates via Lib/os.py. A venv launcher does not.
    base = Path(sys.base_prefix)
    runtime = stage / "runtime/python"
    runtime.mkdir(parents=True)
    for name in ("DLLs", "include", "libs", "tcl"):
        copy_tree(base / name, runtime / name)
    shutil.copytree(base / "Lib", runtime / "Lib", ignore=lambda d, n: ignore(d, n) +
                    (["site-packages"] if Path(d) == base / "Lib" else []))
    for pattern in ("python*.exe", "*.dll", "LICENSE.txt"):
        for path in base.glob(pattern):
            shutil.copy2(path, runtime / path.name)
    copy_tree(ROOT / ".venv/Lib/site-packages", runtime / "Lib/site-packages")
    ffmpeg = Path(r"C:\ProgramData\chocolatey\lib\ffmpeg\tools\ffmpeg")
    tools = stage / "runtime/ffmpeg"
    tools.mkdir()
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        shutil.copy2(ffmpeg / "bin" / name, tools / name)
    shutil.copy2(ffmpeg / "LICENSE", tools / "LICENSE")
    prereqs = stage / "prereqs"
    prereqs.mkdir()
    for name in ("MicrosoftEdgeWebView2RuntimeInstallerX64.exe", "vc_redist.x64.exe"):
        shutil.copy2(ROOT / ".tmp/installer-prereqs" / name, prereqs / name)
    packages = sorted(f"{d.metadata['Name']}=={d.version}" for d in
                      importlib.metadata.distributions(path=[str(runtime / "Lib/site-packages")]))
    (stage / "runtime/requirements-lock.txt").write_text("\n".join(packages) + "\n", encoding="utf-8")
    (stage / "config").mkdir()
    (stage / "config/control-panel-settings.json").write_text(json.dumps({
        "close_behavior": "minimize_to_tray", "acceleration_mode": "sage_attention",
        "sage_attention_enabled": True, "nsfw_enabled": False,
        "nsfw_profile": "aftermidnight", "vram_reserve_gb": 0.0,
    }, indent=2), encoding="utf-8")
    revisions = {}
    for name, path in (("application", ROOT), ("ComfyUI", comfy),
                       ("KJNodes", comfy / "custom_nodes/ComfyUI-KJNodes")):
        repo_root = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if repo_root.returncode or Path(repo_root.stdout.strip()).resolve() != path.resolve():
            revisions[name] = "vendored source included (KJNodes preparation pin: 092ddd7353ecd6ceb31430a79118567f7b97f494)"
            continue
        result = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True)
        dirty = subprocess.run(["git", "-C", str(path), "diff", "--quiet"], capture_output=True).returncode != 0
        revisions[name] = {"base_commit": result.stdout.strip(), "working_tree_modified": dirty,
                           "note": "Installed source files are the exact bundled snapshot."}
    (stage / "runtime/source-revisions.json").write_text(json.dumps(revisions, indent=2), encoding="utf-8")
    validate_source(ROOT, stage)
    total = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file())
    print(json.dumps({"stage": str(stage), "bytes": total, "packages": len(packages)}), flush=True)


if __name__ == "__main__":
    main()
