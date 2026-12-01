import json,os,sys,subprocess
from pathlib import Path
r=Path(__file__).resolve().parents[1]
env=json.loads((r/'deployment/node-env.json').read_text())
os.environ.update(env)
sys.path.insert(0,str(r))
from app.linux_dependencies import dependency_environment
if (r/'scripts/h3-linux-dependencies.json').is_file():
 os.environ.update(dependency_environment(r,dict(os.environ)))
 # 当前进程与exec后的API/Comfy使用相同的、版本化的Linux Python覆盖层。
 for entry in reversed(os.environ.get('PYTHONPATH','').split(os.pathsep)):
  if entry and entry not in sys.path:sys.path.insert(0,entry)
os.environ['MINIMAX_PROJECT_ROOT']=str(r)
from gpu_runtime import ensure_runtime,gpu_info,comfy_args
role='api' if sys.argv[1]=='api' else 'comfy'
runtime_env=dict(os.environ)
from app.cluster_config import coordinator_only
cpu_coordinator=coordinator_only(r)
if cpu_coordinator and role=='comfy':
 raise RuntimeError('当前集群节点仅协调任务，不启动本地 GPU 后端')
runtime=({'ready':True,'python':str(r/'venv/bin/python'),'coordinator_only':True}
         if cpu_coordinator else ensure_runtime(runtime_env,role))
print('GPU_RUNTIME '+json.dumps(runtime,ensure_ascii=False),flush=True)
if not runtime['ready'] and role=='comfy':
 raise RuntimeError(runtime.get('error','GPU runtime unavailable'))
selected_python=runtime['python']
sys.path.insert(0,str(r))
from app.linux_dependencies import prepare_linux_dependencies
if (r/'scripts/h3-linux-dependencies.json').is_file():
 site=Path(subprocess.check_output([selected_python,'-c','import sysconfig;print(sysconfig.get_paths()["purelib"])'],text=True).strip())
 prepare_linux_dependencies(r,Path(env['MINIMAX_COMFY_DIR']),site=site)
gpu={} if cpu_coordinator else gpu_info(runtime_env)
cache=r/'outputs/runtime/compiler-cache'/('sm-'+str(gpu.get('compute_cap','unknown')).replace('.','')+'-'+str(runtime.get('cuda','unknown')))
cache.mkdir(parents=True,exist_ok=True)
os.environ.update(CUDA_CACHE_PATH=str(cache/'cuda'),CUDA_CACHE_MAXSIZE=str(256*1024**2),TORCHINDUCTOR_CACHE_DIR=str(cache/'inductor'),TRITON_CACHE_DIR=str(cache/'triton'))
if sys.argv[1]=='api':
 marker=r/'config/public-release.json'
 public=marker.is_file() and json.loads(marker.read_text()).get('edition')=='video-clone'
 os.chdir(r);os.execv(selected_python,[selected_python,'-m','app.public_server' if public else 'app.server'])
else:
 from app.comfy_client import _install_h3_diagnostics
 _install_h3_diagnostics()
 from app.moody_video import install_linux_gpu_node
 c=Path(env['MINIMAX_COMFY_DIR']);install_linux_gpu_node(r,c);os.chdir(c)
 allocator_args=['--disable-cuda-malloc'] if env.get('MINIMAX_CUDA_ALLOCATOR')=='native' else []
 manifest=json.loads((r/'scripts/h3-linux-dependencies.json').read_text())
 allocator_args += manifest.get('launch_args',[])
 os.execv(selected_python,[selected_python,str(c/'main.py'),'--listen','127.0.0.1','--port','8188',*comfy_args(gpu_info(runtime_env)),*allocator_args,'--disable-auto-launch','--output-directory',str(c/'output')])
