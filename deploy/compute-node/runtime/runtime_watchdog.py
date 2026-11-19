"""Repair idle GPU services; leave active or queued user jobs alone."""
import fcntl,json,os,subprocess,sys,time,urllib.request
from pathlib import Path
from gpu_runtime import ROOT,ensure_runtime


def get(path,port):
    if path=='/api/jobs':
        config_path=ROOT/'config/cluster.json'
        if config_path.exists():
            cluster=json.loads(config_path.read_text())
            if cluster.get('enabled'):
                request=urllib.request.Request(f'http://127.0.0.1:{port}/api/cluster/internal/health',
                    headers={'X-Minimax-Cluster-Key':cluster['secret']})
                health=json.load(urllib.request.urlopen(request,timeout=5))
                return {'items':[{'id':identifier,'status':'running'} for identifier in health['active_ids']]}
    return json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}'+path,timeout=5))


def idle():
    try:
        q=get('/queue',8188)
        if q.get('queue_running') or q.get('queue_pending'):return False
    except (OSError,ValueError):
        # A dead backend has no running GPU prompt; API job checks still apply.
        pass
    try:
        if get('/api/gpu-pool',7890).get('queues_busy'):return False
    except (OSError,ValueError):
        pass
    # Native clone tasks and direct Comfy workflows share the same GPU lock.
    # A reserved task can be waiting before it appears in Comfy's queue.
    sys.path.insert(0,str(ROOT))
    from app.gpu_scheduler import videos_pending
    if videos_pending(ROOT/'outputs'):return False
    endpoints=[('/api/jobs','items'),('/api/clone/tasks','items'),
               ('/api/clone/openjutsu/tasks','items')]
    try:
        public=json.loads((ROOT/'config/public-release.json').read_text()).get('edition')=='video-clone'
    except (OSError,ValueError,AttributeError):
        public=False
    if not public:endpoints.append(('/api/image-studio/jobs','jobs'))
    for path,field in endpoints:
        try:
            if any(j.get('status') in ('queued','running','pending','preparing') for j in get(path,7890).get(field,[])):return False
        except (OSError,ValueError):
            # Never restart a live, unresponsive API with unknown job state.
            ctl=['/root/miniconda3/bin/supervisorctl','-c',str(ROOT/'deployment/supervisord.ini'),'status','minimax-api']
            result=subprocess.run(ctl,capture_output=True,text=True,timeout=10)
            if 'RUNNING' in result.stdout:return False
    return True


def check():
    sys.path.insert(0,str(ROOT))
    from app.cluster_config import local_gpu_disabled
    from app.qwen_node_profile import visible_gpus
    env=dict(os.environ,**json.loads((ROOT/'deployment/node-env.json').read_text()))
    if local_gpu_disabled(ROOT,env):return
    from app.gpu_pool import MAX_GPU_WORKERS, read_inventory
    devices=visible_gpus(env)[:MAX_GPU_WORKERS]
    multi_gpu=len(devices)>1
    if multi_gpu:
        env['CUDA_VISIBLE_DEVICES']=devices[0]['uuid']
    device_ids=[device['uuid'] for device in devices]
    lockpath=ROOT/'outputs/runtime/clone-gpu.lock';lockpath.parent.mkdir(parents=True,exist_ok=True)
    with lockpath.open('a+b') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        if not idle():return
        ctl=['/root/miniconda3/bin/supervisorctl','-c',str(ROOT/'deployment/supervisord.ini')]
        for role,name,port,path in [('comfy','minimax-comfy',8188,'/system_stats'),('api','minimax-api',7890,'/api/status')]:
            if role=='comfy':
                sys.path.insert(0,str(ROOT))
                from app.managed_service import manually_stopped,control_pending
                if manually_stopped(ROOT) or control_pending(ROOT):continue
            before=subprocess.run(ctl+['pid',name],capture_output=True,text=True,timeout=10).stdout.strip()
            if role=='comfy' and multi_gpu:
                inventory=read_inventory(ROOT)
                pid=int(before) if before.isdigit() else 0
                if pid:
                    try: command=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
                    except OSError: continue
                    if any(arg.endswith(b'/deployment/run_service.py') for arg in command) and (
                            inventory is None or [item['uuid'] for item in inventory]==device_ids):
                        continue  # 池自身负责单个 worker 的恢复。
                if idle():
                    subprocess.run(ctl+['restart' if pid else 'start',name],timeout=120,check=False)
                return
            result=ensure_runtime(env,role)
            if not result['ready']:
                print('GPU_RUNTIME_UNAVAILABLE',role,result.get('error'),flush=True)
                continue
            healthy=True
            try:get(path,port)
            except (OSError,ValueError):healthy=False
            current_python=''
            topology_changed=False
            if before.isdigit() and int(before)>0:
                try:
                    current_python=Path(f'/proc/{before}/cmdline').read_bytes().split(b'\0')[0].decode()
                    if role=='api':
                        prefix=b'MINIMAX_LOCAL_GPU_DEVICES='
                        values=Path(f'/proc/{before}/environ').read_bytes().split(b'\0')
                        recorded=next((json.loads(value[len(prefix):]) for value in values if value.startswith(prefix)),[])
                        topology_changed=[device['uuid'] for device in recorded]!=device_ids
                except OSError:pass
            # A separate deployment may temporarily own the port. Do not repeatedly
            # spawn a second service into a healthy listener owned outside Supervisor.
            if healthy and (not before.isdigit() or int(before)==0):
                continue
            if not healthy or current_python!=result['python'] or topology_changed:
                if not idle():return
                print('GPU_RUNTIME_RECOVER',name,flush=True)
                subprocess.run(ctl+['restart',name],timeout=120,check=False)
                # Recheck job state on the next cycle, after the service has started.
                return


if __name__=='__main__':
    while True:
        try:check()
        except Exception as error:print('GPU_RUNTIME_WATCH_ERROR',str(error),flush=True)
        time.sleep(300)
