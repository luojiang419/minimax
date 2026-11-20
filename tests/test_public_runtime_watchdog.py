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


@pytest.mark.parametrize('status',['queued','running','pending','preparing'])
def test_native_clone_blocks_recovery(watchdog,monkeypatch,status):
    monkeypatch.setattr(watchdog,'get',lambda path,port:
        {'items':[{'status':status}]} if path=='/api/clone/openjutsu/tasks' else {})
    assert not watchdog.idle()


def test_reserved_video_blocks_recovery_before_comfy_submission(watchdog,monkeypatch):
    from app import gpu_scheduler
    monkeypatch.setattr(watchdog,'get',lambda *args:{})
    monkeypatch.setattr(gpu_scheduler,'videos_pending',lambda directory:True)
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


def test_watchdog_does_not_restart_intentionally_stopped_comfy(watchdog,monkeypatch):
    from app.managed_service import write_json
    write_json(watchdog.ROOT/'config/backend-service.json',{'desired':'stopped'})
    class Lock:
        def flock(self,*args):pass
        LOCK_EX=1
        LOCK_NB=2
    monkeypatch.setattr(watchdog,'fcntl',Lock())
    (watchdog.ROOT/'deployment').mkdir();(watchdog.ROOT/'deployment/node-env.json').write_text('{}')
    (watchdog.ROOT/'outputs/runtime').mkdir(parents=True)
    monkeypatch.setattr(watchdog,'idle',lambda:True)
    monkeypatch.setattr('app.cluster_config.local_gpu_disabled',lambda *_:False)
    monkeypatch.setattr('app.qwen_node_profile.visible_gpus',lambda *_:[])
    roles=[];monkeypatch.setattr(watchdog,'ensure_runtime',lambda env,role:(roles.append(role) or {'ready':True,'python':'python'}))
    monkeypatch.setattr(watchdog,'get',lambda *args:{})
    monkeypatch.setattr(watchdog.subprocess,'run',lambda *args,**kwargs:SimpleNamespace(stdout='0'))
    watchdog.check()
    assert roles==['api']
