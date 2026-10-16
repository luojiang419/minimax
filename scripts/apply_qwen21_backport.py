"""向已知 H3 0.33.4 源码补入 Qwen 2.1；拒绝改写未知核心版本。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

DATA = Path(__file__).resolve().parent / "qwen21-backport"


def apply_backport(comfy: Path) -> dict:
    patches = json.loads((DATA / "core-patches.json").read_text(encoding="utf-8"))
    prepared = {}
    for relative, patch in patches.items():
        target = comfy / relative
        data = target.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest == patch["after_sha256"]:
            continue
        if digest != patch["before_sha256"]:
            raise ValueError(f"核心文件不是已验证的 H3 基线，停止补丁：{relative}")
        lines = data.decode("utf-8").splitlines(keepends=True)
        for edit in reversed(patch["edits"]):
            lines[edit["start"]:edit["end"]] = edit["lines"]
        output = "".join(lines).encode("utf-8")
        if hashlib.sha256(output).hexdigest() != patch["after_sha256"]:
            raise ValueError(f"补丁输出校验失败：{relative}")
        prepared[relative] = output
    # 所有核心输入和输出均校验后才落盘，不覆盖用户未知改动。
    for relative, data in prepared.items():
        target = comfy / relative
        temporary = target.with_name(target.name + ".qwen-installing")
        temporary.write_bytes(data)
        temporary.replace(target)
    shutil.copytree(DATA / "files", comfy, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    receipt = {"revision": "h3-0.33.4-qwen21.1", "core_sha256": {
        name: spec["after_sha256"] for name, spec in patches.items()
    }}
    (comfy / ".minimax-qwen21.json").write_text(
        json.dumps(receipt, indent=2), encoding="utf-8"
    )
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("comfy_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(apply_backport(args.comfy_dir.resolve()), indent=2))
