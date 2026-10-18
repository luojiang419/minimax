import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def watchdog(tmp_path,monkeypatch):
    monkeypatch.setitem(sys.modules,'fcntl',SimpleNamespace())
    monkeypatch.setitem(sys.modules,'gpu_runtime',SimpleNamespace(ROOT=tmp_path,ensure_runtime=None))
    source=Path(__file__).resolve().parents[1]/'deploy/compute-node/runtime/runtime_watchdog.py'
    spec=importlib.util.spec_from_file_location('public_watchdog_test',source)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    (tmp_path/'config').mkdir()
    (tmp_path/'config/public-release.json').write_text(json.dumps({'edition':'video-clone'}))
    return module


def test_public_idle_does_not_probe_absent_image_api(watchdog,monkeypatch):
    def get(path,port):
        assert path!='/api/image-studio/jobs'
        return {}
    monkeypatch.setattr(watchdog,'get',get)
    assert watchdog.idle()


def test_active_clone_blocks_recovery(watchdog,monkeypatch):
    monkeypatch.setattr(watchdog,'get',lambda path,port:
        {'items':[{'status':'running'}]} if path=='/api/clone/tasks' else {})
    assert not watchdog.idle()


def test_unresponsive_live_api_blocks_recovery(watchdog,monkeypatch):
    def get(path,port):
        if port==7890:raise OSError('timeout')
        return {}
    monkeypatch.setattr(watchdog,'get',get)
    monkeypatch.setattr(watchdog.subprocess,'run',lambda *a,**kw:SimpleNamespace(stdout='minimax-api RUNNING'))
    assert not watchdog.idle()


def test_full_edition_still_checks_image_jobs(watchdog,monkeypatch):
    (watchdog.ROOT/'config/public-release.json').unlink()
    monkeypatch.setattr(watchdog,'get',lambda path,port:
        {'jobs':[{'status':'queued'}]} if path=='/api/image-studio/jobs' else {})
    assert not watchdog.idle()
