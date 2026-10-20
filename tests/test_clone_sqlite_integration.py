import json
import sqlite3
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.clone_center import CloneManager, install_routes


def client_for(manager):
    app = FastAPI()
    install_routes(app, manager.jobs, manager.archive, manager=manager)
    return TestClient(app)


def test_http_task_lifecycle_survives_service_restart(tmp_path):
    manager = CloneManager(Mock(), lambda value: value, root=tmp_path)
    try:
        with client_for(manager) as client, \
             patch.object(manager, "validate_generation"), \
             patch.object(manager.executor, "submit"):
            response = client.post("/api/clone/tasks/generate", json={"prompt": "Saved prompt", "people": []})
            assert response.status_code == 200
            task = response.json()
            id = task["id"]
            manager.update(id, status="done", percent=100, result={"video": "/outputs/saved.mp4"})
            expected = client.get(f"/api/clone/tasks/{id}").json()
    finally:
        manager.executor.shutdown()

    restarted = CloneManager(Mock(), lambda value: value, root=tmp_path)
    try:
        with client_for(restarted) as client:
            response = client.get(f"/api/clone/tasks/{id}")
            assert response.status_code == 200
            assert response.json() == expected
            assert client.get("/api/clone/tasks").json()["items"] == [expected]
        assert not list(tmp_path.glob("*/task.json"))
        assert not list(tmp_path.glob("*/task.tmp"))
    finally:
        restarted.executor.shutdown()


def test_failed_submit_does_not_queue_or_expose_an_unsaved_task(tmp_path):
    manager = CloneManager(Mock(), lambda value: value, root=tmp_path)
    try:
        with patch.object(manager, "validate_generation"), \
             patch.object(manager.executor, "submit") as queue, \
             patch.object(manager.store, "save", side_effect=sqlite3.OperationalError("database is full")):
            with pytest.raises(sqlite3.OperationalError, match="full"):
                manager.submit("generate", {"prompt": "Unsaved"})
        queue.assert_not_called()
        assert manager.tasks == {}
        assert manager.in_flight == set()
        assert manager.store.load() == {}
    finally:
        manager.executor.shutdown()


def test_migrated_analysis_and_depth_are_available_to_http_after_restart(tmp_path):
    records = {}
    for index, kind in enumerate(("analyze", "depth", "region", "generate"), start=1):
        id = f"{index:032x}"
        task = {"id": id, "kind": kind, "status": "done", "created_at": index,
                "request": {"depth_id": f"{2:032x}", "prompt": "Original"},
                "result": {"duration": 2, "video": "/outputs/original.mp4"}}
        records[id] = task
        folder = tmp_path / id
        folder.mkdir()
        (folder / "task.json").write_text(json.dumps(task), encoding="utf-8")
    for _ in range(2):
        manager = CloneManager(Mock(), lambda value: value, root=tmp_path)
        try:
            with client_for(manager) as client:
                for id, task in records.items():
                    assert client.get(f"/api/clone/tasks/{id}").json() == task
                assert len(client.get("/api/clone/tasks").json()["items"]) == 4
        finally:
            manager.executor.shutdown()


def test_legacy_task_can_be_retried_through_http_after_restart(tmp_path):
    id = "a" * 32
    original = {"id": id, "kind": "generate", "status": "done", "created_at": 1,
                "request": {"prompt": "Original snapshot", "depth_id": "b" * 32,
                            "people": [{"image_id": "c" * 32}], "seed": "42", "steps": 20},
                "result": {"video": "/outputs/old.mp4"}}
    folder = tmp_path / id
    folder.mkdir()
    (folder / "task.json").write_text(json.dumps(original), encoding="utf-8")
    manager = CloneManager(Mock(), lambda value: value, root=tmp_path)
    manager.executor.shutdown()
    restarted = CloneManager(Mock(), lambda value: value, root=tmp_path)
    try:
        with client_for(restarted) as client, \
             patch.object(restarted, "validate_generation"), \
             patch.object(restarted.executor, "submit"):
            response = client.post("/api/clone/tasks/generate", json={"retry_of": id, "steps": 8})
            assert response.status_code == 200
            retried = response.json()
            assert retried["id"] != id
            assert retried["request"] == {**original["request"], "steps": 8}
            assert restarted.store.load()[retried["id"]] == retried
            assert client.get(f"/api/clone/tasks/{id}").json() == original
    finally:
        restarted.executor.shutdown()
