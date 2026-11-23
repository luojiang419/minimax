import json
import threading
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import managed_service as module


class Comfy:
    ready=True
    _node_info_cache='old'
    def _is_ready(self):return self.ready
    def check_h3_nodes(self):return {'ok':True,'missing':[]}
    def _get_json(self,*args,**kwargs):return {'queue_running':[],'queue_pending':[]}


@pytest.fixture
def controller(tmp_path):
    c=module.ManagedService(tmp_path,Comfy(),lambda:False,timeout=.5);calls=[]
    def control(action):calls.append(action);c.comfy.ready=action!='stop'
    c.control=control
    yield c,calls
    c.pool.shutdown(wait=True)


def test_restart_waits_for_tasks_and_coalesces_requests(controller):
    c,calls=controller;busy=threading.Event();busy.set();c.busy=busy.is_set
    first=c.request('restart');second=c.request('restart')
    assert first['attempt']==second['attempt'] and module.control_pending(c.root)
    assert not calls and not c.begin_submission()
    busy.clear();c.future.result(timeout=3)
    assert calls==['restart'] and c.status()['state']=='ready'
    assert not module.control_pending(c.root)


def test_manual_stop_survives_status_and_start_clears_it(controller):
    c,calls=controller;c.request('stop');c.future.result(timeout=3)
    assert module.manually_stopped(c.root) and c.status()['state']=='stopped'
    assert not c.begin_submission()
    with pytest.raises(RuntimeError,match='手动停止'):c.ensure_running()
    c.request('start');c.future.result(timeout=3)
    assert not module.manually_stopped(c.root) and c.status()['backend_running']
    assert calls==['stop','start']


def test_stop_drains_inflight_submission_and_rejects_competing_action(controller):
    c,calls=controller;assert c.begin_submission()
    c.request('stop')
    assert not calls
    with pytest.raises(RuntimeError,match='操作正在进行'):c.request('restart')
    c.end_submission();c.future.result(timeout=3)
    assert calls==['stop']


def test_failed_supervisor_action_is_reported(controller):
    c,_=controller
    def fail(action):raise RuntimeError('failed supervisor')
    c.control=fail;c.request('restart');c.future.result(timeout=3)
    assert c.status()['state']=='failed' and not c.status()['restarting']
    assert 'failed supervisor' in c.status()['error']


def test_stale_control_does_not_pause_watchdog(tmp_path):
    path=tmp_path/'outputs/runtime/backend-control.json';path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'pid':999999999,'process_created':0,'restarting':True}))
    assert not module.control_pending(tmp_path)


@pytest.mark.parametrize('managed,state,allowed',[(True,'waiting_idle',True),(True,'restarting',False),(False,'waiting_idle',False)])
def test_accepted_clone_can_enqueue_h3_while_managed_restart_is_draining(monkeypatch,managed,state,allowed):
    from app import jobs
    manager=object.__new__(jobs.JobManager)
    manager._comfy=SimpleNamespace(startup_status=lambda:{'state':state,'restarting':True},_managed_service=managed)
    def reached(data):raise RuntimeError('reached request sanitizer')
    monkeypatch.setattr(jobs,'sanitize_request',reached)
    monkeypatch.setattr('app.workflow_center.Center.resolve',lambda *args,**kwargs:None)
    with pytest.raises(RuntimeError if allowed else ValueError,match='reached request sanitizer' if allowed else '正在切换加速'):
        manager.create({})


def test_routes_guard_generation_and_management_permissions(tmp_path,monkeypatch):
    monkeypatch.setattr(module,'supported',lambda root:True)
    comfy=Comfy();jobs=SimpleNamespace(_comfy=comfy,list_active_jobs=lambda:[])
    clones=SimpleNamespace(lock=threading.Lock(),tasks={});app=FastAPI()
    control=module.install_routes(app,jobs,clones,None,root=tmp_path)
    calls=[]
    def action(kind):calls.append(kind);comfy.ready=kind!='stop'
    control.control=action
    @app.post('/api/generate')
    def generate():return {'created':True}
    try:
        with TestClient(app,client=('127.0.0.1',123)) as client:
            assert client.post('/api/comfy/stop',headers={'Origin':'https://foreign.invalid'}).status_code==403
            assert not calls
            assert client.post('/api/comfy/stop').status_code==200
            control.future.result(timeout=3)
            assert client.post('/api/generate').status_code==503
            assert client.get('/api/comfy/control').json()['manually_stopped']
            # 网页仍在线且状态接口可用。
            assert client.get('/api/comfy/control').status_code==200
        with TestClient(app,client=('192.168.1.9',123)) as client:
            assert client.post('/api/comfy/stop').status_code==403
    finally:control.pool.shutdown(wait=True)
