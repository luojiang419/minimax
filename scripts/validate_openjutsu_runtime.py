"""通过工作台HTTP API实际提交换人，下载成片并执行解码验证；会使用GPU。"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.clone_depth_runtime import find_tool


def validate(base, source, picture, output, length, width, height):
    parsed = urlsplit(base)
    if parsed.scheme not in ('http', 'https') or parsed.username or parsed.password:
        raise ValueError('API地址无效')
    base = base.rstrip('/')
    output.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    assets = []
    for path, kind in ((source, 'video'), (picture, 'image')):
        with path.open('rb') as file:
            response = session.post(base + '/api/clone/assets', data={'kind': kind}, files={'file': (path.name, file)}, timeout=300)
        response.raise_for_status()
        assets.append(response.json())
    payload = {'mode': 'simple', 'source_id': assets[0]['id'], 'pictures': [{'id': assets[1]['id'], 'role': ''}],
               'length': length, 'resolution': 'custom', 'width': width, 'height': height, 'steps': 6,
               'clip_seconds': max(2.5, min(length, 15)), 'seed': 42, 'hat_fix': True, 'no_lip_sync': True}
    response = session.post(base + '/api/clone/openjutsu/tasks', json=payload, timeout=30)
    response.raise_for_status()
    task = response.json()
    (output / 'request.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    deadline, previous = time.monotonic() + 6 * 3600, None
    while time.monotonic() < deadline:
        response = session.get(base + '/api/clone/openjutsu/tasks/' + task['id'], timeout=30)
        response.raise_for_status()
        task = response.json()
        current = (task['status'], task['message'])
        if current != previous:
            print(*current, flush=True)
            previous = current
        (output / 'task.json').write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding='utf-8')
        if task['status'] in ('done', 'error', 'canceled'):
            break
        time.sleep(2)
    if task['status'] != 'done':
        raise RuntimeError('真实生成未完成：' + task['message'])
    response = session.get(base + task['result']['video'], timeout=300)
    response.raise_for_status()
    video = output / 'result.mp4'
    video.write_bytes(response.content)
    ffmpeg, ffprobe = find_tool(ROOT, 'ffmpeg'), find_tool(ROOT, 'ffprobe')
    subprocess.run([ffmpeg, '-v', 'error', '-i', str(video), '-f', 'null', '-'], check=True)
    probe = subprocess.check_output([ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(video)])
    (output / 'ffprobe.json').write_bytes(probe)
    metadata = json.loads(probe)
    stream = next(s for s in metadata['streams'] if s['codec_type'] == 'video')
    if stream['width'] != width or stream['height'] != height or float(metadata['format']['duration']) <= 0:
        raise ValueError('成片尺寸或时长不符合请求')
    digest = hashlib.sha256(response.content).hexdigest()
    print('真实换人及完整解码通过：', video, 'SHA256', digest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-base', default='http://127.0.0.1:7860')
    parser.add_argument('--source-video', type=Path, required=True)
    parser.add_argument('--character', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'outputs/openjutsu-api-validation')
    parser.add_argument('--length', type=float, default=2.5)
    parser.add_argument('--width', type=int, default=384)
    parser.add_argument('--height', type=int, default=256)
    args = parser.parse_args()
    validate(args.api_base, args.source_video, args.character, args.output, args.length, args.width, args.height)
