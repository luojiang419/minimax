"""Generate the verified ModelScope download manifest for an auxiliary runtime delivery."""

import hashlib
import json
import sys
from pathlib import Path


def main(directory: Path, version: str) -> None:
    base = f"MiniMax-H3-{version}-Runtime-Setup"
    names = [f"{base}.exe", *(f"{base}-{index}.bin" for index in range(1, 4))]
    files = []
    for name in names:
        path = directory / name
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for block in iter(lambda: source.read(4 * 1024 * 1024), b""):
                digest.update(block)
        files.append({"name": name, "size": path.stat().st_size, "sha256": digest.hexdigest()})
    (directory / "manifest.json").write_text(
        json.dumps({"version": version, "files": files}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
