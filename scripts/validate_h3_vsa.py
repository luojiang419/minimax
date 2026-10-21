"""在指定本机验证服务比较标准方案与 VSA；保留任务、成片、耗时证据并恢复设置。"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.request
from urllib.parse import quote
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--duration', type=float, default=5)
    parser.add_argument('--resume', action='store_true', help='仅复用同参数且 API 确认完成的已记录任务')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    def request(path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(args.api.rstrip('/') + path, data=data,
                                     headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)

    def save(name, data):
        (output/name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

    def switch(mode):
        request('/api/workbench/command/set_acceleration_mode', {'mode':mode})
        result = request('/api/comfy/restart', {})
        save(mode+'-restart.json', result)
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            status = request('/api/status')
            if status['backend_start']['state'] == 'failed':
                raise RuntimeError(status['backend_start'])
            if status['ready'] and not status['backend_start'].get('restarting'):
                save(mode+'-status.json', status)
                return
            time.sleep(2)
        raise TimeoutError('后端切换超时')

    original = request('/api/workbench/bootstrap')['settings']
    results = []
    payload = {'mode':'keyframes','prompt':'A small white sailboat glides slowly across a calm blue ocean under a clear sky. Gentle waves, a steady wide camera. Soft natural ocean sounds. No dialogue, no music.',
               'duration':args.duration,'resolution':'0.2MP 16:9 - 608x352','steps':12,'seed':20261021}
    try:
        request('/api/workbench/command/set_nsfw_enabled', {'enabled':False})
        for mode in ('standard','vsa_4step'):
            saved = output/(mode+'-completed.json')
            job = None
            if args.resume and saved.is_file():
                previous = json.loads(saved.read_text(encoding='utf-8'))
                candidate = request('/api/jobs/'+previous['id'])
                if (candidate['status'] == 'done' and candidate['acceleration_mode'] == mode
                        and all(candidate.get(key) == payload[key] for key in ('seed','duration','resolution','prompt'))
                        and candidate['steps'] == (4 if mode == 'vsa_4step' else 12)):
                    job = candidate
            if job is None:
                switch(mode)
            # VSA 权重下载独立进行。等待后端真实模型列表出现匹配权重。
            if mode == 'vsa_4step' and job is None:
                deadline = time.monotonic() + 3600
                while not request('/api/status')['h3_nodes'].get('vsa_model_ready'):
                    if time.monotonic() > deadline:
                        raise TimeoutError('VSA 专用权重尚未就绪')
                    time.sleep(5)
            if job is None:
                job = request('/api/generate', payload)
            save(mode+'-submitted.json', job)
            print(mode,'submitted',job['id'],flush=True)
            last = None
            while job['status'] not in ('done','error','canceled'):
                job = request('/api/jobs/'+job['id'])
                if job.get('message') != last:
                    print(mode,job.get('progress'),job.get('message'),flush=True)
                    last = job.get('message')
                time.sleep(2)
            elapsed = job['completed_at'] - job['created_at']
            save(mode+'-completed.json', job)
            if job['status'] != 'done':
                raise RuntimeError(job.get('error') or job)
            video = output/(mode+'.mp4')
            with urllib.request.urlopen(args.api.rstrip('/') + quote(job['output'],safe='/'),timeout=60) as source:
                video.write_bytes(source.read())
            probe = subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(video)],
                                   capture_output=True, check=True, text=True, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            media = json.loads(probe.stdout)
            save(mode+'-ffprobe.json', media)
            # 成片内嵌的真实 ComfyUI 图可在后端重启清空 history 后独立核验。
            embedded = media.get('format',{}).get('tags',{}).get('prompt')
            if embedded:
                save(mode+'-actual-workflow.json',json.loads(embedded))
            result = {'mode':mode,'job_id':job['id'],'steps':job['steps'],'end_to_end_seconds':round(elapsed,3),
                      'run_seconds':round(job['completed_at']-job['started_at'],3),'sampling_timing':job.get('sampling_timing')}
            results.append(result)
            save('results.json',results)
            print('RESULT',json.dumps(result),flush=True)
    finally:
        request('/api/workbench/command/set_nsfw_enabled', {'enabled':original['nsfw_enabled']})
        switch(original['acceleration_mode'])


if __name__ == '__main__':
    main()
