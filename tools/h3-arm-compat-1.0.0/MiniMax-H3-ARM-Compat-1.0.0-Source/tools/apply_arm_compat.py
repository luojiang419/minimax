"""应用、检查或回滚 MiniMax H3 ARM 兼容补丁。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

TEMPORARY_SUFFIX = ".arm-compat-installing"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def safe_relative(value: str) -> Path:
    path = Path(value.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or ":" in value:
        raise ValueError(f"清单包含非法路径：{value}")
    return path


def installed_version(root: Path) -> str:
    try:
        return (root / "config/service-upgrade-version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def build_plan(root: Path, manifest: dict, files_dir: Path) -> list[dict]:
    actions = []
    for entry in manifest["files"]:
        relative = safe_relative(entry["path"])
        source = files_dir / relative
        if not source.is_file() or sha256(source) != entry["sha256"]:
            raise ValueError(f"补丁载荷缺失或校验失败：{relative}")
        target = root / relative
        if not target.is_file():
            action = "create"
        elif sha256(target) == entry["sha256"]:
            action = "unchanged"
        else:
            action = "replace"
        actions.append({"path": relative.as_posix(), "action": action,
                        "target": target, "source": source, "sha256": entry["sha256"]})
    return actions


def apply_patch(root: Path, manifest: dict, files_dir: Path, backup_dir: Path, force: bool) -> dict:
    version = installed_version(root)
    expected = manifest.get("app_version", "")
    if expected and version and version != expected and not force:
        raise ValueError(
            f"安装版本 {version} 与补丁针对的 {expected} 不一致；确认可以覆盖后加 --force 重试")
    actions = build_plan(root, manifest, files_dir)
    counts = {"created": 0, "replaced": 0, "unchanged": 0}
    records = []
    for item in actions:
        if item["action"] == "unchanged":
            counts["unchanged"] += 1
            records.append({"path": item["path"], "action": "unchanged"})
            continue
        target, source = item["target"], item["source"]
        record = {"path": item["path"], "action": item["action"], "existed": target.is_file()}
        relative = safe_relative(item["path"])
        if target.is_file():
            backup = backup_dir / relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup)
            record["backup"] = backup.relative_to(backup_dir).as_posix()
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + TEMPORARY_SUFFIX)
        shutil.copy2(source, temporary)
        temporary.replace(target)
        if sha256(target) != item["sha256"]:
            raise ValueError(f"写入校验失败：{item['path']}")
        counts["created" if item["action"] == "create" else "replaced"] += 1
        records.append(record)
    write_json(backup_dir / "backup.json", {
        "root": str(root), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "version": manifest.get("version", ""), "files": records,
    })
    return {"status": "applied", "root": str(root), "app_version": version,
            "manifest_version": manifest.get("version", ""), "backup_dir": str(backup_dir),
            "counts": counts, "files": records}


def rollback(root: Path, backup_dir: Path) -> dict:
    manifest = read_json(backup_dir / "backup.json")
    restored, removed = [], []
    for item in reversed(manifest["files"]):
        if item["action"] == "unchanged":
            continue
        target = root / safe_relative(item["path"])
        if item.get("existed") and item.get("backup"):
            source = backup_dir / safe_relative(item["backup"])
            if not source.is_file():
                raise ValueError(f"回滚备份缺失：{source}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            restored.append(item["path"])
        else:
            target.unlink(missing_ok=True)
            removed.append(item["path"])
    return {"status": "rolled-back", "restored": restored, "removed": removed}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--files", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--backup-dir", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--rollback", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    try:
        if args.rollback:
            result = rollback(args.root, args.rollback)
        else:
            if not args.files or not args.manifest:
                raise ValueError("需要 --files 与 --manifest")
            manifest = read_json(args.manifest)
            if args.check:
                version = installed_version(args.root)
                actions = build_plan(args.root, manifest, args.files)
                needed = any(item["action"] != "unchanged" for item in actions)
                result = {
                    "status": "repair-needed" if needed else "current",
                    "root": str(args.root), "app_version": version,
                    "manifest_version": manifest.get("version", ""),
                    "app_version_mismatch": bool(
                        manifest.get("app_version") and version and version != manifest["app_version"]),
                    "files": [{"path": item["path"], "action": item["action"]} for item in actions],
                }
            else:
                if not args.backup_dir:
                    raise ValueError("应用补丁需要 --backup-dir")
                result = apply_patch(args.root, manifest, args.files, args.backup_dir, args.force)
    except (OSError, ValueError, KeyError) as error:
        result = {"status": "error", "error": str(error)}
        if args.report:
            write_json(args.report, result)
        print(json.dumps(result, ensure_ascii=False))
        return 1

    if args.report:
        write_json(args.report, result)
    print(json.dumps(result, ensure_ascii=False))
    if args.check and (result.get("status") == "repair-needed" or result.get("app_version_mismatch")):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
