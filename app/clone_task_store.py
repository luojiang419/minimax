"""SQLite persistence for clone snapshots; legacy JSON files are read-only inputs."""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

LOGGER = logging.getLogger(__name__)


class CloneTaskStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.path = self.root / "tasks.sqlite3"
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, payload TEXT, deleted INTEGER NOT NULL DEFAULT 0
            )""")
        self._import_legacy()

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA busy_timeout=30000")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _import_legacy(self):
        with self._connection() as db:
            known = {row[0] for row in db.execute("SELECT id FROM tasks")}
        paths = {}
        for name in ("task.json", "task.tmp"):
            for path in self.root.glob(f"*/{name}"):
                paths.setdefault(path.parent.name, []).append(path)
        for id, candidates in paths.items():
            if id in known or not re.fullmatch(r"[a-f0-9]{32}", id):
                continue
            valid = []
            for path in candidates:
                try:
                    task = json.loads(path.read_text(encoding="utf-8"))
                    if (not isinstance(task, dict) or task.get("id") != id
                            or task.get("status") not in {"queued", "running", "done", "error", "canceled"}
                            or not isinstance(task.get("created_at"), (int, float))
                            or not math.isfinite(task["created_at"])
                            or not isinstance(task.get("kind"), str)):
                        raise ValueError("invalid task snapshot")
                    modified = path.stat().st_mtime
                    updated = task.get("updated_at", modified)
                    if not isinstance(updated, (int, float)) or not math.isfinite(updated):
                        updated = modified
                    valid.append((updated, modified, task))
                except (OSError, ValueError) as exc:
                    LOGGER.warning("无法导入旧复刻任务 %s：%s", path, exc)
            if not valid:
                continue
            # A failed Windows replace can leave the newest snapshot in task.tmp.
            task = max(valid, key=lambda entry: entry[:2])[2]
            with self._connection() as db:
                db.execute("INSERT OR IGNORE INTO tasks(id, payload) VALUES (?, ?)",
                           (id, json.dumps(task, ensure_ascii=False)))

    def load(self):
        with self._connection() as db:
            return {id: json.loads(payload) for id, payload in
                    db.execute("SELECT id, payload FROM tasks WHERE deleted=0")}

    def save(self, task):
        payload = json.dumps(task, ensure_ascii=False)
        with self._connection() as db:
            db.execute("""INSERT INTO tasks(id, payload) VALUES (?, ?)
                ON CONFLICT(id) DO UPDATE SET payload=excluded.payload
                WHERE tasks.deleted=0""", (task["id"], payload))

    def discard(self, id):
        # A tombstone prevents old task.json files from resurrecting cleared tasks.
        with self._connection() as db:
            db.execute("""INSERT INTO tasks(id, payload, deleted) VALUES (?, NULL, 1)
                ON CONFLICT(id) DO UPDATE SET payload=NULL, deleted=1""", (id,))
