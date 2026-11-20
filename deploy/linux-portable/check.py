"""检查已部署的工作台，可选执行真实的 ComfyUI CPU 小图超分测试。"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def request(url, value=None):
    data = json.dumps(value).encode() if value is not None else None
    call = urllib.request.Request(url,data=data,headers={'Content-Type':'application/json'})
    with OPENER.open(call,timeout=8) as response:
        return json.load(response)


def smoke(comfy, model):
    from PIL import Image

    if Path(model).name != model or not model:
        raise ValueError('请只提供 upscale_models 中的模型文件名')
    path=comfy/'models/upscale_models'/model
    if not (comfy/'models').is_symlink() or not path.is_file():
        raise ValueError('缺少通过模型链接访问的权重：'+str(path))
    base='http://127.0.0.1:8188'
    devices=request(base+'/system_stats')['devices']
    if not devices or not all(device.get('type')=='cpu' for device in devices):
        raise ValueError('小图验证仅可在 ComfyUI CPU 模式执行')
    key=uuid.uuid4().hex[:12]
    source=f'portable-smoke-{key}.png'
    image=Image.new('RGB',(16,16))
    image.putdata([(x*16,y*16,(x^y)*16) for y in range(16) for x in range(16)])
    image.save(comfy/'input'/source)
    graph={
        '1':{'class_type':'LoadImage','inputs':{'image':source}},
        '2':{'class_type':'UpscaleModelLoader','inputs':{'model_name':model}},
        '3':{'class_type':'ImageUpscaleWithModel','inputs':{'upscale_model':['2',0],'image':['1',0]}},
        '4':{'class_type':'SaveImage','inputs':{'images':['3',0],'filename_prefix':f'portable-smoke-{key}'}},
    }
    result=request(base+'/prompt',{'prompt':graph})
    identifier=result['prompt_id']
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        record=request(base+'/history/'+identifier).get(identifier)
        if record:
            if record['status']['status_str']!='success':
                raise RuntimeError('CPU 图执行失败：'+str(record['status']))
            output=record['outputs']['4']['images'][0]
            target=(comfy/'output'/output['subfolder']/output['filename']).resolve()
            if not target.is_relative_to((comfy/'output').resolve()):
                raise ValueError('输出路径不属于 ComfyUI')
            with Image.open(target) as rendered:
                rendered.load()
                if rendered.width<=16 or rendered.height<=16:
                    raise RuntimeError('CPU 超分未得到预期尺寸')
                return {'device':'cpu','model':str(path.resolve()),'model_bytes':path.stat().st_size,
                        'prompt_id':identifier,'output':str(target),'size':[rendered.width,rendered.height]}
        time.sleep(1)
    raise TimeoutError('CPU 最小图超分超时')


def threaded_devices(expected):
    inventory = json.loads((ROOT/'outputs/runtime/gpu-workers.json').read_text(encoding='utf-8'))
    workers = inventory['workers']
    if (len(workers) != expected or {w['pid'] for w in workers} != {inventory['pid']}
            or any(w.get('execution_mode') != 'threads' for w in workers)):
        raise RuntimeError('执行槽没有共用一个 ComfyUI 进程')
    result = []
    for index, worker in enumerate(workers):
        port = worker['port']
        devices = request(f'http://127.0.0.1:{port}/system_stats')['devices']
        if len(devices) != 1 or devices[0]['type'] != 'cuda' or devices[0]['index'] != index:
            raise RuntimeError(f'端口 {port} 的 CUDA 设备绑定与执行槽不匹配')
        result.append({'cuda_index':index,'uuid':worker['uuid'],'port':port})
    return {'pid':inventory['pid'],'devices':result}


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--cpu-smoke',action='store_true')
    cli.add_argument('--upscale-model',default='4x-UltraSharp.pth')
    cli.add_argument('--expect-gpus',type=int)
    args=cli.parse_args()
    env=json.loads((ROOT/'deployment/node-env.json').read_text())
    host=env['MINIMAX_WEB_HOST']
    if host in ('0.0.0.0','::'):
        host='::1' if host=='::' else '127.0.0.1'
    if ':' in host:
        host=f'[{host}]'
    base=f"http://{host}:{env['MINIMAX_WEB_PORT']}"
    comfy=Path(env['MINIMAX_COMFY_DIR'])
    models=(comfy/'models').resolve(strict=True)
    h3=(
        'diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors',
        'diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors',
        'text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
        'vae/minimax_h3_video_vae_fp16.safetensors',
        'vae/minimax_h3_audio_vae_fp32.safetensors',
    )
    status=request(base+'/api/gpu-pool')
    nodes=request(base+'/api/cluster/status')
    checks={'linux':request(base+'/api/server-updates/runtime'),'model_dir':str(models),
            'model_link':(comfy/'models').is_symlink(),
            'missing_h3_models':[name for name in h3 if not (models/name).is_file()],
            'gpu_pool':status,'cluster_node':nodes['node_id']}
    if args.expect_gpus is not None:
        ready=sum(row['state'] in {'idle','busy','ready'} for row in status['workers'])
        if ready!=args.expect_gpus:
            raise RuntimeError(f'就绪 GPU 数量为 {ready}，预期 {args.expect_gpus}。请检查日志和 nvidia-smi')
        if env.get('MINIMAX_GPU_WORKER_MODE') == 'threads' and ready > 1:
            checks['threaded_runtime']=threaded_devices(ready)
    if args.cpu_smoke:
        if env.get('MINIMAX_COMFY_CPU')!='1':
            raise ValueError('请在 --mode cpu 安装的实例中运行')
        checks['cpu_smoke']=smoke(comfy,args.upscale_model)
    print(json.dumps(checks,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
