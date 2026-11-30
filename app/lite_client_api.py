"""Lite 的视频辅助计算在服务器执行，客户端只上传素材和接收结果。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request

from fastapi import File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, FileResponse, HTMLResponse

from .clone_depth_runtime import find_tool


def run(command, **options):
    result = subprocess.run(command, stderr=subprocess.PIPE,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0, **options)
    if result.returncode:
        raise ValueError(result.stderr.decode('utf-8', errors='replace').strip())
    return result


def transcode(root, source, destination, options):
    args = [find_tool(root, 'ffmpeg') or 'ffmpeg', '-v', 'error', '-y']
    start, end = options.get('start', 0), options.get('end')
    if start < 0 or end is not None and end <= start:
        raise ValueError('裁切时间范围无效')
    args += ['-ss', str(start), '-i', str(source)]
    if end is not None:
        args += ['-t', str(end-start)]
    limit = int(options.get('maxDimension',1280))
    scale = (f"scale=w='if(gte(iw,ih),max(2,trunc(min({limit},iw)/2)*2),-2)':h='if(gte(iw,ih),-2,max(2,trunc(min({limit},ih)/2)*2))'"
             if limit else "scale=w='max(2,trunc(iw/2)*2)':h='max(2,trunc(ih/2)*2)'")
    if options.get('frameRate'):
        args += ['-r',str(options['frameRate'])]
    args += ['-vf', scale, '-c:v', 'libx264', '-preset', 'fast',
             '-crf', '20', '-c:a', 'aac', '-b:a', '128k', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(destination)]
    run(args, timeout=900)
    maximum = options.get('maxBytes') or options.get('max_bytes') or 50*1024**2
    if destination.stat().st_size > maximum:
        info = probe(root, destination)
        duration = float(info['format']['duration'])
        bitrate = max(64000, int(maximum*8/duration*.90)-128000)
        index = args.index('-crf')
        args[index:index+2] = ['-b:v', str(bitrate)]
        run(args, timeout=900)
        if destination.stat().st_size > maximum:
            raise ValueError('服务器转码后仍超过容量限制，请缩短选区')


def probe(root, source, frames=False):
    command = [find_tool(root, 'ffprobe') or 'ffprobe', '-v', 'error', '-select_streams', 'v:0',
               '-show_entries', 'format=duration:stream=avg_frame_rate'+(':frame=best_effort_timestamp_time' if frames else ''),
               '-of', 'json', str(source)]
    return json.loads(run(command, stdout=subprocess.PIPE, timeout=120).stdout)


def shot_model(root):
    from scripts.shot_dependencies import load_manifest
    spec = load_manifest(root)['assets']['model']
    path = root/'data/lite-server/shot-models'/spec['filename']
    if path.is_file() and path.stat().st_size == spec['size'] and hashlib.sha256(path.read_bytes()).hexdigest() == spec['sha256']:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(spec['urls'][0], timeout=120) as response:
        content = response.read()
    if len(content) != spec['size'] or hashlib.sha256(content).hexdigest() != spec['sha256']:
        raise ValueError('服务器镜头模型校验失败')
    path.write_bytes(content)
    return path


def prediction_cuts(single, many):
    cuts = []
    for values, peak_mode in [(single, True), (many, False)]:
        first = peak = None
        for index in range(len(values)+1):
            if index < len(values) and values[index] > .5:
                if first is None:
                    first = peak = index
                if values[index] > values[peak]:
                    peak = index
            elif first is not None:
                if peak_mode:
                    cuts.append(min(len(values)-1, peak+1))
                elif not any(first <= cut <= index+1 for cut in cuts):
                    cuts.append(min(len(values)-1, (first+index-1)//2+1))
                first = peak = None
    return sorted(set(cuts))


def detect_shots(root, source, directory, options):
    import numpy as np
    mode = options.get('mode', 'fast')
    if mode not in {'fast', 'precise'}:
        raise ValueError('镜头检测模式无效')
    info = probe(root, source, True)
    duration = float(info['format']['duration'])
    times = [float(frame['best_effort_timestamp_time']) for frame in info.get('frames', [])]
    if not times or duration <= 0 or duration > 7200:
        raise ValueError('请使用最长 2 小时的有效视频')
    width, height = (48, 27) if mode == 'precise' else (96, 54)
    raw = directory/'frames.rgb'
    with raw.open('wb') as output:
        run([find_tool(root, 'ffmpeg') or 'ffmpeg', '-v', 'error', '-i', str(source), '-vf', f'scale={width}:{height}',
             '-fps_mode', 'passthrough', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], stdout=output, timeout=900)
    count = raw.stat().st_size//(width*height*3)
    frames = np.memmap(raw, dtype=np.uint8, mode='r', shape=(count, height, width, 3))
    cuts = []
    try:
        if mode == 'precise':
            import onnxruntime as ort
            model = ort.InferenceSession(str(shot_model(root)), providers=['CPUExecutionProvider'])
            single, many = [], []
            for offset in range(0, count, 50):
                batch = np.asarray(frames[np.clip(np.arange(offset-25, offset+75), 0, count-1)], dtype=np.float32)[None]
                result = model.run(None, {model.get_inputs()[0].name: batch})
                single.extend(np.asarray(result[0]).reshape(-1)[25:25+min(50, count-offset)].tolist())
                many.extend(np.asarray(result[1]).reshape(-1)[25:25+min(50, count-offset)].tolist())
            cuts = prediction_cuts(single, many)
        else:
            recent, pending, previous = [], None, None
            def signature(frame):
                flat = np.asarray(frame).reshape(-1, 3)
                hist = np.concatenate([np.bincount(flat[:, c]//16, minlength=16)/len(flat) for c in range(3)])
                return hist, flat.astype(np.float32)
            def difference(a, b):
                return float(np.abs(a[0]-b[0]).sum()/6*.65+np.abs(a[1]-b[1]).mean()/255*.35)
            for index, frame in enumerate(frames):
                current = signature(frame)
                if previous is None:
                    previous = current
                    continue
                score, flash = difference(previous, current), False
                if pending:
                    first, before, threshold = pending
                    distance = difference(before, current)
                    if distance < threshold*.55:
                        pending, flash = None, True
                    elif index-first >= 2:
                        if distance > threshold*.7:
                            cuts.append(first)
                        pending = None
                threshold = max(.18, (sorted(recent)[len(recent)//2] if recent else 0)*3.2)
                if not flash and pending is None and index-(cuts[-1] if cuts else 0) >= 3 and score >= threshold:
                    pending = index, previous, threshold
                recent = (recent+[score])[-24:]
                previous = current
    finally:
        frames._mmap.close()
        del frames
    edges = [0]+[cut for cut in sorted(set(cuts)) if 0 < cut < len(times)]+[len(times)]
    shots = [{'start_frame': a, 'end_frame': b, 'start': times[a] if a else 0,
              'end': times[b] if b < len(times) else duration, 'time_base': 'source-pts'} for a, b in zip(edges, edges[1:])]
    deltas = [b-a for a, b in zip(times, times[1:]) if b > a]
    median = sorted(deltas)[len(deltas)//2] if deltas else 1/24
    clock = {'fps': 1/median, 'variable': any(abs(delta-median) > max(.0001, median*.02) for delta in deltas),
             'frame_count': len(times), 'time_base': 'source-pts'}
    return {'schema': 'studio.shots/v2', 'mode': mode, 'clock': clock, 'frame_times': times, 'fps': clock['fps'], 'shots': shots}


def render_scene(base, options, session):
    worker=Path(__file__).resolve().parents[1]/'scripts/lite_scene_worker.py'
    payload=json.dumps({'base':base,'options':options,'session':session}).encode()
    result=json.loads(run([sys.executable,str(worker)],input=payload,stdout=subprocess.PIPE,timeout=660).stdout)
    return base64.b64decode(result.split(',',1)[1]) if isinstance(result,str) else result


def install_client_routes(router, runtime):
    def authorized(request):
        if runtime.session(request) is None:
            raise HTTPException(401, '请先连接服务器')

    @router.get('/client/scene-page')
    def scene_page():
        return HTMLResponse('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="/api/lan/client/lite-workbench.css"></head><body><script type="module" src="/api/lan/client/lite-workbench.js"></script></body></html>')

    @router.get('/client/lite-workbench.js')
    def scene_javascript():
        return FileResponse(Path(__file__).resolve().parents[1]/'web/lite/ai-set/lite-workbench.js',media_type='text/javascript')

    @router.get('/client/lite-workbench.css')
    def scene_css():
        return FileResponse(Path(__file__).resolve().parents[1]/'web/lite/ai-set/lite-workbench.css',media_type='text/css')

    @router.get('/client/three.js')
    def scene_three():
        return FileResponse(Path(__file__).resolve().parents[1]/'web/ai-set/three.js',media_type='text/javascript')

    @router.post('/client/transcode')
    def transcode_route(request: Request, file: UploadFile = File(...), options: str = Form('{}')):
        authorized(request)
        with tempfile.TemporaryDirectory(prefix='lite-video-') as folder:
            directory = Path(folder)
            source, destination = directory/'source.mp4', directory/'output.mp4'
            source.write_bytes(file.file.read())
            try:
                transcode(runtime.root, source, destination, json.loads(options))
                return Response(destination.read_bytes(), media_type='video/mp4')
            except (ValueError, subprocess.SubprocessError) as error:
                raise HTTPException(400, str(error)) from error

    @router.post('/client/shots')
    def shots_route(request: Request, file: UploadFile = File(...), options: str = Form('{}')):
        authorized(request)
        with tempfile.TemporaryDirectory(prefix='lite-shots-') as folder:
            directory = Path(folder)
            source = directory/'source.mp4'
            source.write_bytes(file.file.read())
            try:
                return detect_shots(runtime.root, source, directory, json.loads(options))
            except (ValueError, subprocess.SubprocessError) as error:
                raise HTTPException(400, str(error)) from error

    @router.post('/client/scene-render')
    def scene_render_route(request: Request, options: dict):
        authorized(request)
        # 浏览器只在服务器启动；不向 Lite 安装包加入渲染运行时。
        base = f'http://127.0.0.1:{request.scope["server"][1]}'
        return Response(render_scene(base, options, request.headers.get('x-minimax-lan-session','')), media_type='image/png' if options.get('frame') is not None else 'video/mp4')

    @router.get('/client/program-worker.js')
    def scene_program_worker():
        return FileResponse(Path(__file__).resolve().parents[1]/'web/ai-set/program-worker.js',media_type='text/javascript')

    @router.get('/client/program-runtime.wasm')
    def scene_program_wasm():
        return FileResponse(Path(__file__).resolve().parents[1]/'web/ai-set/program-runtime.wasm',media_type='application/wasm')

    @router.get('/client/program-runtime.json')
    def scene_program_manifest():
        return FileResponse(Path(__file__).resolve().parents[1]/'web/ai-set/program-runtime.json',media_type='application/json')

    @router.post('/client/scene-program')
    def scene_program_route(request: Request, options: dict):
        authorized(request)
        base = f'http://127.0.0.1:{request.scope["server"][1]}'
        return render_scene(base,{**options,'operation':'program'},request.headers.get('x-minimax-lan-session',''))

    @router.post('/client/comparison')
    def comparison_route(request: Request, options: str = Form('{}'), result: UploadFile | None = File(None)):
        authorized(request)
        from .clone_compare_export import ComparisonView, export_comparison
        payload = json.loads(options)
        with tempfile.TemporaryDirectory(prefix='lite-compare-') as folder:
            directory = Path(folder)
            if payload.get('sourceDataUrl'):
                source = directory/'source.mp4'
                source.write_bytes(base64.b64decode(payload['sourceDataUrl'].split(',', 1)[1]))
            else:
                identifier = payload.get('sourceId') or payload.get('depthId')
                if payload.get('depthId'):
                    source = runtime.clone_manager.folder(identifier)/'clip.mp4'
                else:
                    asset = runtime.clone_manager.asset(identifier)
                    source = runtime.clone_manager.folder(identifier)/asset['file']
            if payload.get('start') is not None and payload.get('end') is not None:
                clip = directory/'source-clip.mp4'
                transcode(runtime.root, source, clip, {'start':payload['start'],'end':payload['end']})
                source = clip
            generated = directory/'generated.mp4'
            if result:
                generated.write_bytes(result.file.read())
            else:
                output = payload['resultVideo']
                if output.startswith('/api/lan/works/'):
                    work = runtime.store.get('works', output.split('/')[-2])
                    generated = Path(work['local_path'])
                else:
                    generated = runtime.storage.output_dir/Path(output).name
            destination = directory/'comparison.mp4'
            export_comparison(source, generated, destination, Path(find_tool(runtime.root, 'ffmpeg') or 'ffmpeg'),
                              Path(find_tool(runtime.root, 'ffprobe') or 'ffprobe'),
                              view=ComparisonView.from_request(payload.get('comparisonView')),
                              upscaled=bool(payload.get('upscaled')), upscale_only=bool(payload.get('upscaleOnly')), upscale_scheme=payload.get('upscaleScheme') or '')
            return Response(destination.read_bytes(), media_type='video/mp4')
