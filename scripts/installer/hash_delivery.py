from __future__ import annotations

import hashlib
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
lines = []
for path in sorted(root.iterdir()):
    if path.is_file() and path.name != "SHA256SUMS.txt":
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{digest}  {path.name}")
        print(f"SHA256 {path.name}", flush=True)
(root / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
