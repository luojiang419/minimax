"""用正式图片队列导出 Krea 同次生成的三个阶段，保存教程对照凭据。"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import time
from pathlib import Path

import requests
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from app import image_studio as module
from app.comfy_client import ComfyClient

OUT=ROOT/'outputs/krea-stage-comparison'
PROMPT=('An editorial documentary portrait of an adult woman in a fully buttoned ivory linen shirt '
        'and a blue jacket, seated in a bright tea house, natural skin texture, fine woven fabric, '
        'soft daylight, waist-up composition, calm expression, fully clothed, no text, no watermark.')
SEED=2026111501


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    output=OUT
    if OUT.exists() and any(OUT.iterdir()):
        index=1
        while (OUT/f'run-{index:03d}').exists():index+=1
        output=OUT/f'run-{index:03d}'
    output.mkdir(parents=True,exist_ok=True)
    original_graph=module.image_graph

    def with_stages(*args,**kwargs):
        graph=original_graph(*args,**kwargs)
        settings=kwargs.get('settings') or {}
        recipe=settings.get('recipe')
        if recipe in {'krea','krea-v5'}:
            for index,images in enumerate((['609',0],['610',0],graph['8']['inputs']['images']),1):
                graph[f'tutorial_stage_{index}']={'class_type':'SaveImage','inputs':{
                    'images':images,'filename_prefix':f'Workbench/tutorial-comparison/{recipe}-stage-{index}'}}
        return graph

    # 仅在本验证进程追加保存输出，不改正式模块文件和用户工作流配置。
    module.image_graph=with_stages
    studio=module.ImageStudio(ComfyClient(),output/'jobs')
    summary=[]
    try:
        for workflow_id in ('krea-simple','krea-v5'):
            folder=output/workflow_id
            folder.mkdir(exist_ok=True)
            job=studio.create(module.ImageRequest(workflow_id=workflow_id,prompt=PROMPT,
                size='512x640',steps=8,seed=SEED,n=1,optimize_prompt=False))
            print(json.dumps({'workflow':workflow_id,'job':job['id']},ensure_ascii=False),flush=True)
            previous=None;deadline=time.monotonic()+1200
            while True:
                job=studio.get('jobs',job['id'])
                progress=(job.get('status'),job.get('phase'),job.get('message'))
                if progress!=previous:
                    print(json.dumps({'workflow':workflow_id,'progress':progress},ensure_ascii=False),flush=True)
                    previous=progress
                if job['status'] in {'completed','failed','canceled'}:break
                if time.monotonic()>deadline:
                    studio.cancel(job['id']);raise TimeoutError('阶段对比任务超过20分钟，已请求取消本任务')
                time.sleep(.5)
            (folder/'job.json').write_text(json.dumps(job,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            if job['status']!='completed':raise RuntimeError(job.get('error') or job.get('message'))
            item=job['images'][0];base=item['backend_url'];prompt_id=item['prompt_id']
            response=requests.get(f'{base}/history/{prompt_id}',timeout=15);response.raise_for_status()
            history=response.json()[prompt_id]
            (folder/'history.json').write_text(json.dumps(history,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            stages=[]
            for index in range(1,4):
                saved=history['outputs'][f'tutorial_stage_{index}']['images'][0]
                result=requests.get(base+'/view',params=saved,timeout=30);result.raise_for_status()
                path=folder/f'stage-{index}.png';path.write_bytes(result.content)
                with Image.open(io.BytesIO(result.content)) as image:size=image.size
                stages.append({'stage':index,'file':path.name,'width':size[0],'height':size[1],
                    'sha256':hashlib.sha256(result.content).hexdigest()})
            settings=job['workflow_settings']
            provenance={'workflow_id':workflow_id,'job_id':job['id'],'prompt_id':prompt_id,
                'prompt':PROMPT,'seed':SEED,'steps':job['steps'],
                'models':{key:Path(value).name for key,value in settings['components'].items()},
                'sampling':{key:history['prompt'][2].get(key) for key in ('599','647','842','663')},
                'stages':stages,'source':'本机正式图片队列，同一次生成的阶段输出'}
            (folder/'provenance.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            summary.append(provenance)
            print(json.dumps({'workflow':workflow_id,'stages':stages},ensure_ascii=False),flush=True)
        (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    finally:
        module.image_graph=original_graph
        studio.executor.shutdown(wait=True)


if __name__=='__main__':
    main()
