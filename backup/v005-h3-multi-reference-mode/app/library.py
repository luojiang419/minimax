from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

from .config import WEB_OUTPUT_DIR, WORK_LIBRARY_FILE


@dataclass
class WorkItem:
    id: str
    output: str
    filename: str
    prompt: str
    resolution: str
    duration: float
    steps: int
    seed: int | None
    mode: str
    first_frame: str | None
    last_frame: str | None
    reference_images: list[str]
    created_at: float
    completed_at: float
    elapsed_seconds: float


class WorkLibrary:
    def __init__(self) -> None:
        self._lock = Lock()
        WEB_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        WORK_LIBRARY_FILE.parent.mkdir(parents=True, exist_ok=True)

    def add(self, item: WorkItem) -> None:
        with self._lock:
            items = self._read()
            items.insert(0, asdict(item))
            self._write(items[:200])

    def list(self) -> list[dict]:
        with self._lock:
            return self._read()

    def delete(self, work_id: str) -> bool:
        with self._lock:
            items = self._read()
            kept = []
            removed: dict | None = None
            for item in items:
                if item.get("id") == work_id:
                    removed = item
                else:
                    kept.append(item)
            if not removed:
                return False

            output_name = Path(str(removed.get("filename", ""))).name
            if output_name:
                output_file = (WEB_OUTPUT_DIR / output_name).resolve()
                if _is_inside(output_file, WEB_OUTPUT_DIR.resolve()) and output_file.exists():
                    output_file.unlink()
            self._write(kept)
            return True

    def _read(self) -> list[dict]:
        if not WORK_LIBRARY_FILE.exists():
            return []
        try:
            data = json.loads(WORK_LIBRARY_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            backup = WORK_LIBRARY_FILE.with_name(f"works-corrupt-{int(time.time())}.json")
            WORK_LIBRARY_FILE.replace(backup)
            return []
        return data if isinstance(data, list) else []

    def _write(self, items: list[dict]) -> None:
        tmp = WORK_LIBRARY_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(WORK_LIBRARY_FILE)


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
