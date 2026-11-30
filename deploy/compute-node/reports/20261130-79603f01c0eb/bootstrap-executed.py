import hashlib,json,os,shutil,subprocess,sys,time,urllib.request,zipfile
from pathlib import Path
r=Path('/root/minimax-node');e=r/'outputs/deploy364'
assert not r.exists(),'新部署目录已存在，先核对现场，禁止盲目重装'
assert not Path('/root/minimax-comfy').exists()
r.mkdir();e.mkdir(parents=True)
base=Path('/root/ComfyUI')
before={'hostname':os.uname().nodename,'base_comfy_version':(base/'comfyui_version.py').read_text(),'base_queue':json.load(urllib.request.urlopen('http://127.0.0.1:6006/queue')),'old_panel_sha256':hashlib.sha256(Path('/root/zealman-app/server.js').read_bytes()).hexdigest()}
assert not before['base_queue']['queue_running'] and not before['base_queue']['queue_pending']
(e/'before.json').write_text(json.dumps(before,ensure_ascii=False,indent=2))
with zipfile.ZipFile('/tmp/linux364-bootstrap.zip') as z:z.extractall(r)
manifest=json.loads(Path('/tmp/linux364-manifest.json').read_text())
archive=Path('/tmp/minimax-server-linux-0.1.29.zip')
assert archive.stat().st_size==manifest['asset']['size'] and hashlib.sha256(archive.read_bytes()).hexdigest()==manifest['asset']['sha256']
with zipfile.ZipFile(archive) as z:z.extractall(r)
for name in ('logs','config','models','vendor','outputs/web','outputs/runtime','data'):(r/name).mkdir(parents=True,exist_ok=True)
comfy=Path('/root/minimax-comfy');comfy.mkdir()
for name in ('input','output','models','custom_nodes'):(comfy/name).mkdir()
subprocess.run(['/root/miniconda3/bin/python','-m','venv','--system-site-packages',str(r/'venv')],check=True)
node_env=json.loads((r/'deployment/node-env.json').read_text())
node_env.update(PATH='/root/miniconda3/bin:/usr/local/cuda/bin:/usr/local/bin:/usr/bin:/bin',MINIMAX_COMFY_DIR=str(comfy),MINIMAX_COMFY_PYTHON=str(r/'venv/bin/python'),MINIMAX_PROJECT_ROOT=str(r),MINIMAX_RUNTIME_ROOT=str(r/'outputs/runtime/gpu-runtimes'))
(r/'deployment/node-env.json').write_text(json.dumps(node_env,indent=2))
os.environ.update(node_env);sys.path.insert(0,str(r));sys.path.insert(0,str(r/'deployment'))
(r/'config/control-panel-settings.json').write_text(json.dumps({'generation_engine':'local','acceleration_mode':'standard','sage_attention_enabled':False,'default_steps':8,'nsfw_enabled':False,'vram_reserve_gb':0,'free_gpu_cache_after_task':False}))
(r/'config/gateway.json').write_text(json.dumps({'restrictNetwork':False}))
(r/'config/server-updates.json').write_text(json.dumps({'policy':'automatic','checkIntervalSeconds':21600}))
(r/'deployment/cache-policy.json').write_text(json.dumps({'threshold_gib':.5,'target_gib':.1,'min_age_seconds':21600,'check_interval_seconds':21600}))
conf=r/'deployment/supervisord.ini';conf.write_text(conf.read_text()+'\n[include]\nfiles=server-updater.conf\n')
(r/'gateway-runtime/node_modules').symlink_to('/root/zealman-app/node_modules',target_is_directory=True)
from app.linux_updates import UpdateEngine
receipt=UpdateEngine(r).inspect_archive(archive,manifest)
(e/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
(e/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
from app.linux_dependencies import prepare_linux_dependencies,dependency_environment
print('PREPARING_COMPLETE_LINUX_DEPENDENCIES',flush=True)
prepare_linux_dependencies(r,comfy,emit=lambda percent,message:print('DEPENDENCY',percent,message,flush=True))
os.environ.update(dependency_environment(r,dict(os.environ)))
env=dict(os.environ)
with (r/'logs/model-preparation.log').open('ab',buffering=0) as log:
    models=subprocess.Popen([str(r/'venv/bin/python'),'-u',str(r/'deployment/prepare_models.py')],env=env,stdout=log,stderr=subprocess.STDOUT)
with (r/'logs/llama-build.log').open('ab',buffering=0) as log:
    llama=subprocess.Popen([str(r/'venv/bin/python'),'-u',str(r/'deployment/build-llama.py')],env=env,stdout=log,stderr=subprocess.STDOUT)
(e/'background.json').write_text(json.dumps({'models_pid':models.pid,'llama_pid':llama.pid}))
print('MODELS_AND_LLAMA_PREPARING',models.pid,llama.pid,flush=True)
# 新服务先启动并检查本地API，入口切换只在健康后执行。
subprocess.run(['/root/miniconda3/bin/supervisord','-c',str(conf)],env=env,check=True)
for attempt in range(120):
    try:
        status=json.load(urllib.request.urlopen('http://127.0.0.1:7890/api/status',timeout=5))
        if status.get('backend',{}).get('ready'):break
    except (OSError,ValueError):pass
    time.sleep(2)
else:raise RuntimeError('新API或Comfy未就绪，保持旧面板入口')
print('NEW_BACKEND_READY',flush=True)
import psutil
panel=psutil.Process(836)
assert str(panel.cwd())=='/root/zealman-app' and panel.cmdline()==['node','server.js'],panel.cmdline()
queue=json.load(urllib.request.urlopen('http://127.0.0.1:6006/queue'))
assert not queue['queue_running'] and not queue['queue_pending']
panel.terminate();panel.wait(timeout=20)
subprocess.run(['/root/miniconda3/bin/supervisord','-c',str(r/'deployment/gateway-supervisord.ini')],env=env,check=True)
entry=Path('/etc/autodl.sh')
assert not entry.exists(),'现有开机入口须先核对'
entry.write_text('#!/usr/bin/env bash\nset -euo pipefail\nexport PATH=/root/miniconda3/bin:/usr/local/cuda/bin:/usr/local/bin:/usr/bin:/bin\nexport MINIMAX_COMFY_DIR=/root/minimax-comfy\nexec bash /root/minimax-node/deployment/start-node.sh\n')
entry.chmod(0o755)
from node_monitor.agent import runtime_environment,access_urls
report={'success':True,'version':manifest['version'],'source_commit':receipt['source_commit'],'access_urls':access_urls(runtime_environment()),'models_pid':models.pid,'llama_pid':llama.pid,'old_panel_stopped_pid':836,'base_comfy_preserved':psutil.pid_exists(2674)}
(e/'bootstrap-result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print('BOOTSTRAP_SUCCESS '+json.dumps(report,ensure_ascii=False),flush=True)
