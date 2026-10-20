import json
import os
import sqlite3
import stat
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.clone_task_store import CloneTaskStore


def snapshot(id="a" * 32, **extra):
    return {"id": id, "kind": "generate", "status": "done", "created_at": 1,
            "request": {"prompt": "人物动作", "people": [{"image": "person.png"}]},
            "result": {"video": "/outputs/clip.mp4"}, **extra}


def test_sqlite_roundtrip_keeps_complete_snapshot(tmp_path):
    store = CloneTaskStore(tmp_path)
    task = snapshot(percent=100, prompt_schema="clone/v1")
    store.save(task)
    assert CloneTaskStore(tmp_path).load() == {task["id"]: task}
    assert not list(tmp_path.glob("*/task.*"))
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_legacy_import_does_not_overwrite_sqlite_or_resurrect_deleted_tasks(tmp_path):
    task = snapshot()
    folder = tmp_path / task["id"]
    folder.mkdir()
    legacy = folder / "task.json"
    legacy.write_text(json.dumps(task), encoding="utf-8")
    original = legacy.read_bytes()
    store = CloneTaskStore(tmp_path)
    assert store.load()[task["id"]] == task
    store.save({**task, "message": "Updated"})
    assert CloneTaskStore(tmp_path).load()[task["id"]]["message"] == "Updated"
    store.discard(task["id"])
    store.save(task)
    assert CloneTaskStore(tmp_path).load() == {}
    assert legacy.read_bytes() == original


def test_invalid_legacy_records_do_not_block_other_tasks(tmp_path):
    good = snapshot()
    for id, content in [(good["id"], json.dumps(good)), ("b" * 32, "broken"),
                        ("c" * 32, "[]"), ("d" * 32, json.dumps({**good, "id": "../bad"}))]:
        folder = tmp_path / id
        folder.mkdir()
        (folder / "task.json").write_text(content, encoding="utf-8")
    assert CloneTaskStore(tmp_path).load() == {good["id"]: good}


def test_independent_connections_can_save_concurrently(tmp_path):
    stores = [CloneTaskStore(tmp_path), CloneTaskStore(tmp_path)]

    def save(index):
        stores[index % 2].save(snapshot(id=f"{index:032x}", percent=index))

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(save, range(40)))
    tasks = CloneTaskStore(tmp_path).load()
    assert len(tasks) == 40
    assert all(tasks[f"{i:032x}"]["percent"] == i for i in range(40))


def test_temporary_write_lock_is_waited_out(tmp_path):
    store = CloneTaskStore(tmp_path)
    started = threading.Event()

    def save():
        started.set()
        store.save(snapshot())

    db = sqlite3.connect(store.path)
    try:
        db.execute("BEGIN IMMEDIATE")
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(save)
            assert started.wait(timeout=5)
            try:
                future.result(timeout=0.2)
                raise AssertionError("Write unexpectedly bypassed the database lock")
            except TimeoutError:
                pass
            db.commit()
            future.result(timeout=5)
    finally:
        db.close()
    assert store.load() == {"a" * 32: snapshot()}


def test_process_exit_keeps_committed_data_and_rolls_back_partial_transaction(tmp_path):
    store = CloneTaskStore(tmp_path)
    task = snapshot()
    store.save(task)
    code = """import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('BEGIN IMMEDIATE')
db.execute('UPDATE tasks SET payload=?', ('partial',))
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", code, str(store.path)], check=True, timeout=10)
    assert CloneTaskStore(tmp_path).load() == {task["id"]: task}


@pytest.mark.skipif(os.name != "nt", reason="Windows read-only replacement semantics")
def test_readonly_legacy_file_blocks_replace_but_not_sqlite_persistence(tmp_path):
    task = snapshot()
    folder = tmp_path / task["id"]
    folder.mkdir()
    legacy = folder / "task.json"
    legacy.write_text(json.dumps(task), encoding="utf-8")
    temporary = folder / "task.tmp"
    temporary.write_text("replacement", encoding="utf-8")
    legacy.chmod(stat.S_IREAD)
    try:
        with pytest.raises(PermissionError) as error:
            temporary.replace(legacy)
        assert error.value.winerror == 5
        store = CloneTaskStore(tmp_path)
        store.save({**task, "message": "Saved without replacing the read-only record"})
        assert CloneTaskStore(tmp_path).load()[task["id"]]["message"].startswith("Saved")
        store.discard(task["id"])
        assert CloneTaskStore(tmp_path).load() == {}
        assert json.loads(legacy.read_text(encoding="utf-8")) == task
    finally:
        legacy.chmod(stat.S_IWRITE)
