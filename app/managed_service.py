"""Linux节点通过Supervisor控制生成后端，网页/API保持在线。"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil
from starlette.requests import Request

from .cluster_config import local_gpu_disabled
from .process_lock import InterProcessLock

ACTIVE={'queued','running','pending','preparing','submitting'}


def read_json(path,default):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return default


def write_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.new')
    temporary.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');os.replace(temporary,path)


def supported(root):
    return os.name!='nt' and os.environ.get('MINIMAX_MANAGED_NODE')=='1' and (root/'deployment/supervisord.ini').is_file()


def supervisor_command(root):
    local = Path(root) / 'venv/bin/supervisorctl'
    binary = local if local.is_file() else '/root/miniconda3/bin/supervisorctl'
    return [str(binary), '-c', str(Path(root) / 'deployment/supervisord.ini')]


def manually_stopped(root):
    return read_json(root/'config/backend-service.json',{}).get('desired')=='stopped'


def control_pending(root):
    state=read_json(root/'outputs/runtime/backend-control.json',{})
    if not state.get('restarting'):return False
    try:return psutil.Process(state['pid']).create_time()==state['process_created']
    except (KeyError,psutil.Error):return False


class ManagedService:
    def __init__(self,root,comfy,busy,*,timeout=600,gpu_pool=None):
        self.root=Path(root);self.comfy=comfy;self.busy=busy;self.timeout=timeout
        self.gpu_pool=gpu_pool
        self.lock=threading.RLock();self.submissions=0;self.future=None
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='managed-comfy')
        self.state_path=self.root/'outputs/runtime/backend-control.json'
        self.state={'state':'stopped' if manually_stopped(self.root) else 'idle','restarting':False,
                    'message':'生成后端已手动停止' if manually_stopped(self.root) else '正在检查生成后端','error':None,'attempt':0}
        self._save()

    def _save(self):
        write_json(self.state_path,{**self.state,'pid':os.getpid(),'process_created':psutil.Process().create_time()})

    def update(self,**changes):
        with self.lock:self.state.update(changes);self._save()

    def status(self):
        with self.lock:state=dict(self.state)
        running=self.comfy._is_ready() or bool(self.gpu_pool and self.gpu_pool.enabled and self.gpu_pool.ready_client())
        if not state['restarting'] and state['state']!='failed':
            state.update(state='ready' if running else 'stopped',message='生成服务运行正常' if running else '生成后端已停止，网页保持在线')
        return {**state,'backend_running':running,'manually_stopped':manually_stopped(self.root),'managed':True}

    def blocked(self):
        with self.lock:return self.state['restarting'] or manually_stopped(self.root)

    def begin_submission(self):
        with self.lock:
            if self.blocked():return False
            self.submissions+=1;return True

    def end_submission(self):
        with self.lock:self.submissions=max(0,self.submissions-1)

    def control(self,action):
        if action not in {'start','stop','restart'}:raise ValueError('生成服务操作无效')
        command=supervisor_command(self.root)+[action,'minimax-comfy']
        result=subprocess.run(command,capture_output=True,text=True,timeout=150)
        output=(result.stdout+result.stderr).lower()
        harmless=(action=='start' and ('already_started' in output or 'already started' in output)) or (action=='stop' and ('not_running' in output or 'not running' in output)) or (action=='restart' and 'minimax-comfy: started' in output)
        if result.returncode and not harmless:
            raise RuntimeError('Supervisor操作失败：'+(result.stdout+result.stderr)[-600:])

    def _wait_ready(self):
        deadline=time.monotonic()+self.timeout
        while time.monotonic()<deadline:
            if self.comfy._is_ready():return
            time.sleep(.5)
        raise RuntimeError('生成服务启动超时，请查看ComfyUI托管日志')

    def ensure_running(self):
        if manually_stopped(self.root):raise RuntimeError('生成后端已手动停止，请先在首页点击启动服务')
        if self.comfy._is_ready():return
        if local_gpu_disabled(self.root):raise RuntimeError('当前节点无可用的本地 GPU')
        with InterProcessLock(self.root/'outputs/runtime/supervisor-control.lock',180):
            self.control('start');self._wait_ready()

    def stop_for_repair(self):
        with InterProcessLock(self.root/'outputs/runtime/supervisor-control.lock',180):
            if self.gpu_pool and self.gpu_pool.enabled:
                client=self.gpu_pool.ready_client(primary_only=True)
                if client:
                    client._stop_exclusive_local_backend()
                else:
                    raise RuntimeError('无法确认主卡 worker 的进程身份')
            else:
                self.control('stop')

    def request(self,action):
        if action not in {'start','stop','restart'}:raise ValueError('生成服务操作无效')
        if action!='stop' and local_gpu_disabled(self.root):raise RuntimeError('当前节点无可用的本地 GPU')
        with self.lock:
            if self.future and not self.future.done():
                if self.state.get('action')==action or (action in {'start','restart'} and self.state.get('action') in {'start','restart'}):return self.status()
                raise RuntimeError('已有生成服务操作正在进行，请等待完成')
            if action=='start':write_json(self.root/'config/backend-service.json',{'desired':'running'})
            self.state.update(state='waiting_idle',restarting=True,action=action,error=None,
                              attempt=self.state['attempt']+1,message={'start':'正在启动生成服务','stop':'等待当前任务结束后停止生成服务','restart':'等待当前任务结束后重启生成服务'}[action])
            self._save();self.future=self.pool.submit(self._run,action)
            return dict(self.state)

    def _run(self,action):
        try:
            deadline=time.monotonic()+6*3600
            while True:
                if time.monotonic()>deadline:raise RuntimeError('等待当前生成任务完成超时，请重试服务操作')
                with self.lock:submitting=self.submissions>0
                if submitting or self.busy():time.sleep(.5);continue
                try:
                    with InterProcessLock(self.root/'outputs/runtime/clone-gpu.lock',.2):
                        with self.lock:submitting=self.submissions>0
                        if submitting or self.busy():continue
                        self.update(state={'start':'starting','stop':'stopping','restart':'restarting'}[action],
                                    message={'start':'正在启动生成服务','stop':'正在停止生成服务','restart':'正在重启生成服务并应用当前加速配置'}[action])
                        write_json(self.root/'config/backend-service.json',{'desired':'stopped' if action=='stop' else 'running'})
                        with InterProcessLock(self.root/'outputs/runtime/supervisor-control.lock',180):
                            self.control(action)
                            self.comfy._node_info_cache=None
                            if action!='stop':self._wait_ready()
                        if action!='stop':
                            from .config import acceleration_mode
                            check=(self.comfy.check_h3_nodes(allow_vsa_preparation=True)
                                   if acceleration_mode() == 'vsa_4step' else self.comfy.check_h3_nodes())
                            if not check['ok']:raise RuntimeError('生成服务节点检查失败：'+', '.join(check['missing']))
                        for kind in ('image','video'):(self.root/f'outputs/runtime/{kind}-model-resident.json').unlink(missing_ok=True)
                        self.update(state='stopped' if action=='stop' else 'ready',restarting=False,
                                    message='生成服务已停止，网页保持在线' if action=='stop' else '生成服务已启动，当前配置已生效',completed_at=time.time())
                        return
                except TimeoutError:time.sleep(.2)
        except Exception as error:
            self.update(state='failed',restarting=False,error=str(error),message='生成服务操作失败：'+str(error))


def install_routes(app,jobs,clone_manager,image_studio,*,root):
    if not supported(root):return None
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse
    from .qwen_keys import check_management_request
    gpu_pool=getattr(jobs,'gpu_pool',None)

    def busy():
        if jobs.list_active_jobs():return True
        if (getattr(app.state,'batch_tasks',None) and app.state.batch_tasks.busy()
                and getattr(app.state,'managed_service',None) and app.state.managed_service.state.get('action')!='start'):return True
        with clone_manager.lock:
            if any(t['status'] in ACTIVE or t.get('upscale_status')=='running' for t in clone_manager.tasks.values()):return True
        openjutsu=getattr(clone_manager,'openjutsu',None)
        if openjutsu is not None:
            with openjutsu.lock:
                if any(t['status'] in ACTIVE or t.get('upscale_status')=='running' for t in openjutsu.tasks.values()):return True
        if image_studio and any(j['status'] in ACTIVE for j in image_studio.list('jobs')):return True
        if gpu_pool and gpu_pool.enabled:return gpu_pool.busy_queues()
        # 原生ComfyUI任务不一定登记在工作台队列中。
        try:
            q=jobs._comfy._get_json('/queue',timeout=5)
            return bool(q.get('queue_running') or q.get('queue_pending'))
        except (OSError,ValueError):return False

    control=ManagedService(root,jobs._comfy,busy,gpu_pool=gpu_pool);jobs._comfy._managed_service=control
    app.state.managed_service=control

    def manage(request):
        check_management_request(request)
        if (root/'config/public-release.json').exists():
            from .public_settings import is_owner
            if not is_owner(request,root):raise HTTPException(401,'请先解锁实例设置')
    control.authorize=manage

    @app.get('/api/comfy/control')
    def status():return control.status()

    @app.post('/api/comfy/stop')
    def stop(request:Request):
        manage(request)
        try:
            state=control.request('stop');return {'ok':True,'message':state['message'],'backend_start':state}
        except RuntimeError as error:raise HTTPException(409,str(error)) from error

    @app.middleware('http')
    async def guard_submission(request,call_next):
        path=request.url.path
        guarded=request.method=='POST' and (path in {'/api/generate','/api/generate-upload','/api/image-studio/jobs','/api/clone/interval-batches','/api/upscale'}
            or path.startswith(('/api/clone/tasks/generate','/api/clone/openjutsu/tasks','/api/clone/interval-batches/','/v1/images/generations','/v1/images/edits')))
        if not guarded:return await call_next(request)
        if not control.begin_submission():
            return JSONResponse({'detail':'生成服务正在切换或已停止，请等待完成或在首页启动服务'},status_code=503,headers={'Retry-After':'5'})
        try:return await call_next(request)
        finally:control.end_submission()

    if manually_stopped(root) and jobs._comfy._is_ready():control.request('stop')
    return control
