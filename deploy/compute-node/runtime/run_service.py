"""启动托管 API、单卡后端或固定到物理显卡的 ComfyUI worker。"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'scripts/h3-linux-dependencies.json'
sys.path.insert(0, str(ROOT))


def prepare_dependencies(python, comfy):
    if MANIFEST.is_file():
        from app.linux_dependencies import prepare_linux_dependencies

        site = subprocess.check_output(
            [python, '-c', 'import sysconfig; print(sysconfig.get_paths()["purelib"])'], text=True,
        ).strip()
        prepare_linux_dependencies(ROOT, comfy, site=Path(site))


def main():
    role = sys.argv[1]
    worker = role == 'comfy-worker'
    configured = json.loads((ROOT / 'deployment/node-env.json').read_text(encoding='utf-8'))
    if worker:
        configured['CUDA_VISIBLE_DEVICES'] = os.environ['CUDA_VISIBLE_DEVICES']
    os.environ.update(configured)
    os.environ['MINIMAX_PROJECT_ROOT'] = str(ROOT)
    if MANIFEST.is_file():
        from app.linux_dependencies import dependency_environment

        os.environ.update(dependency_environment(ROOT, dict(os.environ)))
        for entry in reversed(os.environ.get('PYTHONPATH', '').split(os.pathsep)):
            if entry and entry not in sys.path:
                sys.path.insert(0, entry)

    from app.cluster_config import coordinator_only
    from app.gpu_pool import MAX_GPU_WORKERS, worker_output, worker_port
    from app.managed_service import manually_stopped
    from app.qwen_node_profile import capability, visible_gpus
    from gpu_runtime import comfy_args, ensure_runtime, ensure_worker_runtime

    environment = dict(os.environ)
    devices = [] if coordinator_only(ROOT) else visible_gpus(environment)[:MAX_GPU_WORKERS]
    comfy = Path(configured['MINIMAX_COMFY_DIR'])
    cpu_comfy = configured.get('MINIMAX_COMFY_CPU') == '1'
    if role != 'api' and (not (devices or cpu_comfy) or manually_stopped(ROOT)):
        print('跳过 ComfyUI 启动：当前未启用本地 GPU 或生成服务已手动停止', flush=True)
        return

    if role == 'comfy' and len(devices) > 1:
        from app.comfy_client import _install_h3_diagnostics

        mode = configured.get('MINIMAX_GPU_WORKER_MODE', 'processes')
        if mode == 'threads':
            from gpu_runtime import probe

            profiles = {(d['name'], capability(d), d['memory_mib']) for d in devices}
            if len(profiles) != 1 or capability(devices[0]) < 8:
                raise RuntimeError('线程模式需要同型号、同显存容量的 NVIDIA Ampere 或更新架构 GPU')
            runtime = ensure_runtime(environment,'comfy')
            if not runtime['ready']:
                raise RuntimeError(runtime.get('error','CUDA 环境不可用'))
            python = runtime['python']
            prepare_dependencies(python,comfy)
            for device in devices:
                result = probe(python,{**environment,'CUDA_VISIBLE_DEVICES':device['uuid']})
                if not result['ready']:
                    raise RuntimeError(f"线程模式 CUDA 验证失败 {device['uuid']}：{result.get('error','')}")
            _install_h3_diagnostics()
            paths = Path(configured.get('MINIMAX_COMFY_OUTPUT_DIR',comfy/'output'))
            lanes = [{'uuid':d['uuid'],'port':worker_port(index),
                      'output':str(worker_output(paths,d['uuid'],index==0))}
                     for index,d in enumerate(devices)]
            spec = {'root':str(ROOT),'input':configured.get('MINIMAX_COMFY_INPUT_DIR',str(comfy/'input')),
                    'lanes':lanes,'args':comfy_args(devices[0])}
            environment.update(CUDA_VISIBLE_DEVICES=','.join(d['uuid'] for d in devices),
                               MINIMAX_THREADED_SPEC=json.dumps(spec))
            os.chdir(comfy)
            os.execve(python,[python,str(ROOT/'app/comfy_thread_host.py')],environment)
        elif mode == 'processes':
            from app.linux_gpu_workers import supervise

            prepare_dependencies(configured['MINIMAX_COMFY_PYTHON'], comfy)
            _install_h3_diagnostics()
            supervise(ROOT, environment, devices)
        else:
            raise ValueError('MINIMAX_GPU_WORKER_MODE 需要是 processes 或 threads')
        return

    if role == 'api':
        os.environ['MINIMAX_LOCAL_GPU_DEVICES'] = json.dumps(devices)
        # 原生辅助推理、独立模型和旧流程仍与主卡共用原有 GPU 锁。
        if len(devices) > 1:
            os.environ['CUDA_VISIBLE_DEVICES'] = devices[0]['uuid']
            environment = dict(os.environ)

    device = devices[0] if devices else None
    if worker:
        runtime = ensure_worker_runtime(environment, device['uuid'])
    elif device:
        runtime = ensure_runtime(environment, role)
    else:
        runtime = {'ready': True, 'python': str(ROOT / 'venv/bin/python'), 'local_gpu': False}
    print('GPU_RUNTIME ' + json.dumps(runtime, ensure_ascii=False), flush=True)
    if not runtime['ready'] and role != 'api':
        raise RuntimeError(runtime.get('error', 'GPU runtime unavailable'))
    python = runtime['python']
    if not worker:
        prepare_dependencies(python, comfy)
    if device:
        architecture = device['compute_cap'].replace('.', '') or 'unknown'
        cache = ROOT / 'outputs/runtime/compiler-cache' / f"sm-{architecture}-{runtime.get('cuda', 'unknown')}"
        cache.mkdir(parents=True, exist_ok=True)
        os.environ.update(CUDA_CACHE_PATH=str(cache / 'cuda'), CUDA_CACHE_MAXSIZE=str(256 * 1024**2),
                          TORCHINDUCTOR_CACHE_DIR=str(cache / 'inductor'), TRITON_CACHE_DIR=str(cache / 'triton'))
    if role == 'api':
        marker = ROOT / 'config/public-release.json'
        public = marker.is_file() and json.loads(marker.read_text()).get('edition') == 'video-clone'
        os.chdir(ROOT)
        os.execv(python, [python, '-m', 'app.public_server' if public else 'app.server'])
        return

    if not worker:
        from app.comfy_client import _install_h3_diagnostics
        _install_h3_diagnostics()
    port = int(sys.argv[2]) if worker else worker_port(0)
    primary = not worker or sys.argv[3] == 'primary'
    output = worker_output(Path(configured.get('MINIMAX_COMFY_OUTPUT_DIR', comfy / 'output')),
                           device['uuid'] if device else 'cpu', primary)
    output.mkdir(parents=True, exist_ok=True)
    args = comfy_args(device) if device else ['--cpu']
    if device and configured.get('MINIMAX_CUDA_ALLOCATOR') == 'native':
        args.append('--disable-cuda-malloc')
    if MANIFEST.is_file():
        args += json.loads(MANIFEST.read_text(encoding='utf-8')).get('launch_args', [])
    if not primary:
        location = ROOT / 'outputs/runtime/gpu-worker-data' / device['uuid']
        for name in ('user', 'temp'):
            (location / name).mkdir(parents=True, exist_ok=True)
        args += ['--user-directory', str(location / 'user'), '--temp-directory', str(location / 'temp')]
    input_dir = Path(configured.get('MINIMAX_COMFY_INPUT_DIR', comfy / 'input'))
    os.chdir(comfy)
    os.execv(python, [python, str(comfy / 'main.py'), '--listen', '127.0.0.1', '--port', str(port),
                      *args, '--disable-auto-launch',
                      '--input-directory', str(input_dir), '--output-directory', str(output)])


if __name__ == '__main__':
    main()
