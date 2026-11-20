"""同一 ComfyUI 进程中的独立队列、端口和执行线程。"""
from __future__ import annotations

import asyncio
from contextlib import nullcontext
import json
import logging
import os
from pathlib import Path
import signal
import sys
import threading
import time
from types import SimpleNamespace

from comfy_thread_state import CheckedModules, CURRENT, Lane, file_matches, use_lane, verify_core
from linux_process_identity import linux_start_ticks

# 仅开放经过代码检查的初始图。节点会在普通进程模式中照常安装。
NODES = frozenset({
    'UNETLoader', 'CLIPLoader', 'VAELoader', 'CLIPTextEncode', 'ConditioningZeroOut',
    'EmptyLatentImage', 'LoadImage', 'ImageScale', 'MiniMaxH3ImageToVideo',
    'MiniMaxH3ReferenceToVideo', 'RandomNoise', 'KSamplerSelect', 'BasicScheduler',
    'BasicGuider', 'SamplerCustomAdvanced', 'KSampler', 'VAEDecode', 'VAEDecodeAudio',
    'MiniMaxUnboundedBasicScheduler',
    'CreateVideo', 'SaveVideo', 'SaveImage', 'UpscaleModelLoader', 'ImageUpscaleWithModel',
    'H3ReleaseBackendCache',
})
SAMPLERS = frozenset({'euler','res_multistep'})
CUSTOM = ('h3_generation_diagnostics','minimax_unbounded_scheduler')


def unsupported(prompt):
    if not isinstance(prompt, dict):
        return '任务图格式无效'
    for node in prompt.values():
        if not isinstance(node, dict):
            return '任务节点格式无效'
        name, inputs = node.get('class_type'), node.get('inputs', {})
        if not isinstance(name, str) or name not in NODES:
            return f'线程模式暂未开放节点 {name}'
        if not isinstance(inputs, dict):
            return '任务节点参数格式无效'
        if name in {'KSampler', 'KSamplerSelect'}:
            sampler = inputs.get('sampler_name')
            if not isinstance(sampler, str) or sampler not in SAMPLERS:
                return '线程模式当前支持 Euler 和 RES Multistep 采样'
        # PyTorch 权重文件仅用于 CPU 超分验收，H3 权重用独立的写时复制映射。
        for key in ('unet_name', 'clip_name', 'vae_name'):
            if key in inputs and (not isinstance(inputs[key], str) or
                                  not inputs[key].lower().endswith(('.safetensors','.sft'))):
                return '线程模式的 H3 权重须采用 safetensors 格式'
    return None


def request_scope(lane, web):
    @web.middleware
    async def middleware(request, handler):
        with use_lane(lane):
            if request.method == 'POST' and request.path in {'/prompt','/api/prompt'}:
                try:
                    data = await request.json()
                except ValueError:
                    return web.json_response({'error':'任务请求无效'},status=400)
                reason = unsupported(data.get('prompt')) if isinstance(data, dict) else '任务请求无效'
                if reason:
                    return web.json_response({'error':reason+'。可切回进程模式执行该工作流。'},status=422)
            return await handler(request)
    return middleware


def install_server_scope(server):
    base = server.PromptServer
    default = None

    class ServerMeta(type(base)):
        @property
        def instance(cls):
            lane = CURRENT.get()
            return lane.server if lane else default

        @instance.setter
        def instance(cls, value):
            nonlocal default
            lane = CURRENT.get()
            if lane:
                lane.server = value
            else:
                default = value

    class ScopedServer(base, metaclass=ServerMeta):
        pass

    server.PromptServer = ScopedServer


def publish(path, pid, created, start_ticks, lanes):
    rows = [{'uuid':lane.uuid,'port':lane.port,'ready':True,'pid':pid,
             'created':created,'start_ticks':start_ticks,'execution_mode':'threads'} for lane in lanes]
    temporary = path.with_suffix('.threads-new')
    temporary.write_text(json.dumps({'schema':1,'pid':pid,'created':created,
                                     'start_ticks':start_ticks,'updated':time.time(),
                                     'workers':rows}), encoding='utf-8')
    temporary.replace(path)


def run():
    spec = json.loads(os.environ.pop('MINIMAX_THREADED_SPEC'))
    root = Path(spec['root'])
    comfy = Path.cwd()
    manifest = json.loads((root/'scripts/h3-linux-dependencies.json').read_text(encoding='utf-8'))
    if manifest.get('comfy_version') != '0.43.0':
        raise RuntimeError('线程模式当前要求 ComfyUI 0.43.0')
    files = manifest['backend']['files']
    verify_core(comfy, files)
    for name in CUSTOM:
        relative = f'custom_nodes/{name}/__init__.py'
        target = comfy / relative
        source = root/'comfy_extensions'/name/'__init__.py'
        if not file_matches(target, manifest['nodes']['files'][relative]) and (
                name != 'h3_generation_diagnostics' or not source.is_file() or target.read_bytes()!=source.read_bytes()):
            raise RuntimeError('未通过线程模式自定义节点校验：'+name)
    sys.path.insert(0,str(comfy))
    sys.meta_path.insert(0,CheckedModules(comfy, files))
    # 显式使用 CPU 模式仅限隔离验收。生产启动器传入 CUDA UUID 顺序。
    cpu = spec.get('cpu',False)
    primary = spec['lanes'][0]
    sys.argv = [str(comfy/'main.py'),'--listen','127.0.0.1','--port',str(primary['port']),
        '--output-directory',primary['output'],'--input-directory',spec['input'],
        '--disable-auto-launch','--disable-assets','--disable-partner-nodes',
        '--disable-all-custom-nodes','--disable-dynamic-vram','--disable-async-offload',
        '--disable-pinned-memory','--disable-comfy-compiler',
        '--whitelist-custom-nodes',*CUSTOM]
    sys.argv += ['--cpu'] if cpu else spec['args']
    import main
    import psutil
    import torch
    from aiohttp import web
    from app.assets.manager import default_asset_manager

    if not cpu and torch.cuda.device_count()!=len(spec['lanes']):
        raise RuntimeError('实际 CUDA 卡数与线程配置不一致')
    install_server_scope(main.server)
    lanes=[Lane(row['uuid'],row['port'],torch.device('cpu' if cpu else f'cuda:{index}'),
                Path(row['output'])) for index,row in enumerate(spec['lanes'])]
    for lane in lanes:
        lane.output.mkdir(parents=True,exist_ok=True)
    inventory = root/'outputs/runtime/gpu-workers.json'
    inventory.parent.mkdir(parents=True,exist_ok=True)
    loop=asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    stop=asyncio.Event()
    fault=[]
    runners=[]
    publications=[]

    def report_worker_failure(lane, error):
        fault.append((lane.uuid,error))
        stop.set()

    def execute(lane):
        try:
            with use_lane(lane), (nullcontext() if cpu else torch.cuda.device(lane.device)):
                main.prompt_worker(lane.server.prompt_queue,lane.server,lane.server.asset_manager)
        except BaseException as error:
            loop.call_soon_threadsafe(report_worker_failure,lane,error)

    for sig in (signal.SIGTERM,signal.SIGINT):
        loop.add_signal_handler(sig,stop.set)
    # 启动标准 primary 初始化一次，保留自定义节点注册和内置节点探测。
    # 由本启动器在所有监听器初始化后创建实际执行线程。
    class DeferredThread:
        def __init__(self, *, target, args, daemon):
            if target is not main.prompt_worker:
                raise RuntimeError('ComfyUI 主线程注册入口已变化')
        def start(self):
            pass

    original_threading=main.threading
    main.threading=SimpleNamespace(Thread=DeferredThread)
    try:
        with use_lane(lanes[0]):
            main.start_comfyui(loop)
    finally:
        main.threading=original_threading
    # 启动时已恢复过一次。运行期间不能让空闲槽改写其他槽正在使用的函数。
    main.hook_breaker_ac10a0=SimpleNamespace(restore_functions=lambda:None)

    async def serve():
        import folder_paths

        for index,lane in enumerate(lanes):
            with use_lane(lane):
                if index:
                    directory=root/'outputs/runtime/thread-lanes'/lane.uuid
                    for name in ('user','temp','previews'):
                        (directory/name).mkdir(parents=True,exist_ok=True)
                    folder_paths.set_user_directory(str(directory/'user'))
                    folder_paths.set_temp_directory(str(directory/'temp'))
                    folder_paths.set_previews_directory(str(directory/'previews'))
                    folder_paths.set_output_directory(str(lane.output))
                    server=main.server.PromptServer(loop,default_asset_manager())
                    server.add_routes()
                    main.hijack_progress(server)
                server=lane.server
                server.app.middlewares.insert(0,request_scope(lane,web))
                await server.setup()
                runner=web.AppRunner(server.app,access_log=None)
                await runner.setup()
                runners.append(runner)
                await web.TCPSite(runner,'127.0.0.1',lane.port).start()
                publications.append(asyncio.create_task(server.publish_loop()))

        for lane in lanes:
            threading.Thread(target=execute,args=(lane,),name=f'comfy-{lane.uuid}',daemon=True).start()
        created=psutil.Process().create_time()
        start_ticks=linux_start_ticks(os.getpid())
        logging.info('ComfyUI 同进程线程已启动，共 %s 个执行槽，PID %s',len(lanes),os.getpid())
        while not stop.is_set():
            publish(inventory,os.getpid(),created,start_ticks,lanes)
            try:
                await asyncio.wait_for(stop.wait(),1)
            except asyncio.TimeoutError:
                pass
        if fault:
            uuid,error=fault[0]
            raise RuntimeError(f'执行线程异常退出：{uuid}') from error

    async def cleanup():
        inventory.unlink(missing_ok=True)
        for task in publications:
            task.cancel()
        if publications:
            await asyncio.gather(*publications,return_exceptions=True)
        for runner in reversed(runners):
            await runner.cleanup()
        for lane in lanes:
            if lane.server and lane.server.client_session:
                await lane.server.client_session.close()

    try:
        loop.run_until_complete(serve())
    finally:
        loop.run_until_complete(cleanup())
        loop.close()


if __name__ == '__main__':
    run()
