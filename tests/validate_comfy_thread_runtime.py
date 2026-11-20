"""使用真正的 ComfyUI CPU 进程验证四个独立执行线程。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import sys
from threading import Barrier, Event
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image


HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch(port,path,body=None,raw=False):
    data=json.dumps(body).encode() if body is not None else None
    with HTTP.open(urllib.request.Request(f'http://127.0.0.1:{port}{path}',data=data,
            headers={'Content-Type':'application/json'}),timeout=5) as response:
        return response.read() if raw else json.load(response)


def until(lookup,timeout=60):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:
            result=lookup()
            if result:
                return result
        except (OSError,ValueError):
            pass
        time.sleep(.04)
    raise AssertionError('验证等待超时')


def graph(filename, output):
    return {
        '1': {'class_type':'LoadImage','inputs':{'image':filename}},
        '2': {'class_type':'UpscaleModelLoader','inputs':{'model_name':'4x-UltraSharp.pth'}},
        '3': {'class_type':'ImageUpscaleWithModel','inputs':{'upscale_model':['2',0],'image':['1',0]}},
        '4': {'class_type':'SaveImage','inputs':{'images':['3',0],'filename_prefix':output}},
    }


def active(port,prompt):
    return any(item[1]==prompt for item in fetch(port,'/queue')['queue_running'])


def output(port,prompt):
    item=until(lambda: fetch(port,'/history/'+prompt).get(prompt))
    assert item['status']['status_str']=='success',item['status']
    name=item['outputs']['4']['images'][0]
    with Image.open(io.BytesIO(fetch(port,'/view?'+urllib.parse.urlencode(name),raw=True))) as image:
        image.load()
        return list(image.size)


def verify_dispatch(root, workbench, slots, image, label):
    sys.path.insert(0, str(workbench))
    from app.gpu_pool import GpuPool

    os.environ['MINIMAX_COMFY_PORT'] = str(slots[0]['port'])
    os.environ['MINIMAX_GPU_WORKER_PORT_BASE'] = str(slots[1]['port'])
    devices = [{'uuid': slot['uuid']} for slot in slots]
    pool = GpuPool(root, root/'outputs', devices=devices)
    occupied = Barrier(5)
    start = Event()
    waiting = Event()

    def run(index):
        with pool.lease(waiting.set, lambda: None, timeout=30) as (client, _, device):
            if index < 4:
                occupied.wait(10)
                assert start.wait(10)
            port = client.worker.port
            submitted = fetch(port,'/prompt',{'prompt':graph(image,f'{label}-dispatch-{index}')})
            assert output(port,submitted['prompt_id']) == [96,96]
            return device['uuid']

    with ThreadPoolExecutor(5) as executor:
        first = [executor.submit(run,i) for i in range(4)]
        occupied.wait(10)
        fifth = executor.submit(run,4)
        try:
            assert waiting.wait(5) and not fifth.done()
        finally:
            start.set()
        assert {future.result() for future in first} == {device['uuid'] for device in devices}
        assert fifth.result() in {device['uuid'] for device in devices}


def verify(root, workbench=None):
    inv=until(lambda: json.loads((root/'outputs/runtime/gpu-workers.json').read_text()))
    slots=inv['workers']
    assert len(slots)==4 and all(w['execution_mode']=='threads' for w in slots)
    assert set(w['pid'] for w in slots)=={inv['pid']}
    ports=[w['port'] for w in slots]
    for port in ports:
        assert fetch(port,'/system_stats')['devices'][0]['type']=='cpu'

    label=uuid.uuid4().hex[:10]
    small=label+'-small.png'
    large=label+'-large.png'
    Image.new('RGB',(24,24),'navy').save(root/'input'/small)
    Image.new('RGB',(160,160),'orange').save(root/'input'/large)

    try:
        fetch(ports[0],'/prompt',{'prompt':{'1':{'class_type':'UnknownNode','inputs':{}}}})
    except urllib.error.HTTPError as error:
        assert error.code==422 and 'UnknownNode' in error.read().decode()
    else:
        raise AssertionError('未知节点未被拦截')

    with ThreadPoolExecutor(4) as pool:
        prompts=list(pool.map(lambda port: fetch(port,'/prompt',{'prompt':graph(small,label)})['prompt_id'],ports))
        assert len(set(prompts))==4

        def overlapping():
            running=sum(pool.map(lambda pair:active(*pair),zip(ports,prompts)))
            return running if running>=2 else None

        overlap=until(overlapping,timeout=5)
        sizes=list(pool.map(lambda pair:output(*pair),zip(ports,prompts)))
    assert sizes==[[96,96]]*4
    for position,port in enumerate(ports):
        assert fetch(port,'/history/'+prompts[(position+1)%4])=={}
        assert list((root/f'output-{position}').glob(label+'*.png'))

    cancelled=fetch(ports[0],'/prompt',{'prompt':graph(large,label+'-cancel')})['prompt_id']
    parallel=fetch(ports[1],'/prompt',{'prompt':graph(large,label+'-keep')})['prompt_id']
    until(lambda: active(ports[0],cancelled) and active(ports[1],parallel))
    time.sleep(.15)
    assert fetch(ports[0],f'/api/jobs/{cancelled}/cancel',{})['cancelled']
    fetch(ports[2],'/free',{'unload_models':True,'free_memory':True},raw=True)
    record=until(lambda: fetch(ports[0],'/history/'+cancelled).get(cancelled))
    assert any(message[0]=='execution_interrupted' for message in record['status']['messages']),record
    assert output(ports[1],parallel)==[640,640]
    if workbench:
        verify_dispatch(root,workbench,slots,small,label)
    return {'pid':inv['pid'],'ports':ports,'device':'cpu','observed_simultaneous':overlap,
            'four_real_outputs':sizes,'history_isolated':True,'targeted_cancel':True,
            'sibling_survived_cancel_and_free':True,'unknown_node_rejected':True,
            'fifth_waits_then_uses_free_slot':bool(workbench)}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--workbench',type=Path)
    args=parser.parse_args()
    print(json.dumps(verify(args.root,args.workbench),ensure_ascii=False,indent=2))
