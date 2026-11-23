"""把已校验的 Qwen 主模型制作成固定哈希分卷，供魔塔可靠上传和自动合并。"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(output: Path):
    manifest_path = ROOT / "scripts/qwen21-models.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    relative = "diffusion_models/qwen-image-2.1-UC-Q6_K.gguf"
    spec = manifest["models"][relative]
    source = ROOT / "vendor/ComfyUI/models" / relative
    with source.open("rb") as stream:
        if source.stat().st_size != spec["size"] or hashlib.file_digest(stream, "sha256").hexdigest() != spec["sha256"]:
            raise ValueError("主模型未通过原始 SHA-256 校验")
    output.mkdir(parents=True, exist_ok=True)
    parts = []
    with source.open("rb") as stream:
        remaining = spec["size"]
        while remaining:
            name = f"{source.name}.part{len(parts):02d}"
            target = output / name
            temporary = target.with_name(name + ".building")
            digest, written = hashlib.sha256(), 0
            size = min(512 * 1024 * 1024, remaining)
            with temporary.open("wb") as part:
                while written < size:
                    data = stream.read(min(8 * 1024 * 1024, size - written))
                    if not data:
                        raise EOFError("主模型在分卷过程中被截断")
                    part.write(data)
                    digest.update(data)
                    written += len(data)
            if target.exists():
                with target.open("rb") as old:
                    if hashlib.file_digest(old, "sha256").hexdigest() != digest.hexdigest():
                        raise FileExistsError(f"存在不同内容的分卷，禁止覆盖：{target}")
                temporary.unlink()
            else:
                temporary.replace(target)
            parts.append({"name": name, "size": written, "sha256": digest.hexdigest(),
                          "urls": [f"https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/image-models/{manifest['version']}/{name}"]})
            remaining -= written
            print(name, written, flush=True)
    spec["parts"] = parts
    spec.pop("urls", None)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "release/qwen21-model-parts")
    main(parser.parse_args().output.resolve())
