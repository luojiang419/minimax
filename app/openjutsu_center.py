"""新版克隆中心：复用工作台素材、后端和GPU锁，任务独立持久化。"""
from __future__ import annotations

import copy
import json
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from .clone_task_store import CloneTaskStore
from .config import COMFY_DIR, COMFY_INPUT_DIR, COMFY_OUTPUT_DIR, OUTPUT_DIR, ROOT_DIR, WEB_OUTPUT_DIR
from .openjutsu_workflow import DEFAULTS, KINDS, build, inspect, normalize


class Canceled(InterruptedError):
    pass


class OpenjutsuManager:
    def __init__(self, clone, comfy, root=None):
        self.clone, self.comfy = clone, comfy
        self.root = Path(root or clone.root / 'openjutsu')
        self.root.mkdir(parents=True, exist_ok=True)
        self.store = CloneTaskStore(self.root)
        self.tasks = self.store.load()
        self.lock = threading.RLock()
        pool = getattr(getattr(clone, 'jobs', None), 'gpu_pool', None)
        self.gpu_pool = pool if pool and pool.enabled is True else None
        self.executor = ThreadPoolExecutor(max_workers=self.gpu_pool.parallelism if self.gpu_pool else 1,
                                           thread_name_prefix='openjutsu')
        self.upscale_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='openjutsu-upscale')
        self.futures = {}
        self.execution_clients = {}
        for task in self.tasks.values():
            if task['status'] not in ('done', 'error', 'canceled'):
                self.update(task['id'], status='error', message='服务重启，任务执行已停止，可重新提交')
            if task.get('upscale_status') == 'running':
                self.update(task['id'], upscale_status='failed', upscale_error='服务重启，超分未完成，可重试')
        if isinstance(getattr(self.clone, 'tasks', None), dict):
            for task in list(self.clone.tasks.values()):
                if task.get('kind') == 'generate' and task.get('upscale_status') == 'running':
                    self.clone.update(task['id'], upscale_status='failed', upscale_error='服务重启，超分未完成，可重试')

    def get(self, key):
        with self.lock:
            if key in self.tasks:
                return copy.deepcopy(self.tasks[key])
        legacy = self.clone.get(key)
        if not isinstance(legacy, dict) or legacy.get('kind') != 'generate':
            raise ValueError('克隆任务不存在')
        return self.legacy_snapshot(legacy)

    @staticmethod
    def legacy_snapshot(task):
        task = copy.deepcopy(task)
        task['engine'] = 'legacy'
        task['progress'] = task.get('progress', task.get('percent', 0))
        if task['status'] not in ('queued', 'running'):
            task['completed_at'] = task.get('completed_at') or task.get('updated_at')
        return task

    def list_tasks(self):
        with self.lock:
            items = copy.deepcopy(list(self.tasks.values()))
        if isinstance(getattr(self.clone, 'tasks', None), dict):
            with self.clone.lock:
                items.extend(self.legacy_snapshot(task) for key, task in self.clone.tasks.items()
                             if task.get('kind') == 'generate' and key not in self.tasks)
        return sorted(items, key=lambda task: task['created_at'], reverse=True)

    def update(self, key, **changes):
        with self.lock:
            if key not in self.tasks:
                self.clone.update(key, **changes)
                return
            task = {**self.tasks[key], **changes, 'updated_at': time.time()}
            if task['status'] in ('done', 'error', 'canceled'):
                if task.get('completed_at') is None:
                    task['completed_at'] = task['updated_at']
                if task.get('started_at') is not None:
                    task['elapsed_seconds'] = max(0, task['completed_at'] - task['started_at'])
            self.store.save(task)
            self.tasks[key] = task

    def check(self, key):
        if self.get(key).get('cancel_requested'):
            raise Canceled('任务已取消')

    def validate(self, data):
        data = normalize(data)
        source = self.clone.asset(data.get('source_id'), 'video')
        data['source_name'] = source.get('name', '')
        if data['start'] >= source['duration']:
            raise ValueError('开始时间超出源视频')
        length = data['length'] or source['duration'] - data['start']
        if length < 2 or data['start'] + length > source['duration'] + .04:
            raise ValueError('所选视频区间须至少2秒且位于源视频内')
        data['length'] = min(length, source['duration'] - data['start'])
        if any(point['frame'] >= round(data['length'] * 24) for point in data.get('paint', []) + data.get('placement', [])):
            raise ValueError('区域关键帧须位于所选视频片段内')
        for picture in data['pictures']:
            self.clone.asset(picture.get('id'), 'image')
        return data

    def submit(self, data):
        data = copy.deepcopy(self.validate(data))
        key = uuid.uuid4().hex
        task = {'id': key, 'kind': data['mode'], 'engine': 'openjutsu', 'request': data, 'status': 'queued',
                'created_at': time.time(), 'progress': 0, 'message': '等待生成', 'cancel_requested': False}
        with self.lock:
            self.store.save(task)
            self.tasks[key] = task
            self.futures[key] = self.executor.submit(self.run, key)
        return self.get(key)

    def cancel(self, key):
        task = self.get(key)
        if task.get('engine') == 'legacy':
            return self.legacy_snapshot(self.clone.cancel(key))
        if task['status'] in ('done', 'error', 'canceled'):
            return task
        self.update(key, cancel_requested=True, message='正在确认停止')
        if task['status'] == 'queued' and self.futures.get(key) and self.futures[key].cancel():
            self.update(key, status='canceled', message='排队任务已取消', completed_at=time.time())
            return self.get(key)
        if task.get('prompt_id'):
            # 后端定向取消；只有执行循环确认退出后才写canceled终态。
            try:
                with self.lock:
                    client = self.execution_clients.get(key)
                if client:
                    client.cancel_prompt(task['prompt_id'])
                elif not (self.gpu_pool and self.gpu_pool.enabled):
                    self.comfy.cancel_prompt(task['prompt_id'])
            except Exception as exc:
                self.update(key, message='停止尚未确认，将继续重试：' + str(exc))
        return self.get(key)

    def prepare_files(self, key, data):
        destination = COMFY_INPUT_DIR / 'openjutsu' / key
        destination.mkdir(parents=True, exist_ok=True)
        source = self.clone.asset(data['source_id'], 'video')
        video = destination / ('source' + Path(source['file']).suffix)
        shutil.copy2(self.clone.folder(source['id']) / source['file'], video)
        pictures = []
        for index, picture in enumerate(data['pictures']):
            asset = self.clone.asset(picture['id'], 'image')
            target = destination / f'picture-{index + 1}.png'
            shutil.copy2(self.clone.folder(asset['id']) / asset['file'], target)
            pictures.append(target.relative_to(COMFY_INPUT_DIR).as_posix())
        return video.relative_to(COMFY_INPUT_DIR).as_posix(), pictures

    def run(self, key):
        from .gpu_scheduler import finish_video, mark_video_models, release_image_models, reserve_video, video_gpu_slot
        observer = None
        pooled = self.gpu_pool and self.gpu_pool.enabled
        if not pooled:
            reserve_video(OUTPUT_DIR, key)
        try:
            self.check(key)
            def waiting():
                self.update(key, message='等待空闲 GPU')
            def check():
                self.check(key)
            slot = self.gpu_pool.lease(waiting, check) if pooled else video_gpu_slot(OUTPUT_DIR, waiting, check=check)
            with slot as assignment:
                comfy, directory = self.comfy, OUTPUT_DIR
                if assignment:
                    comfy, directory, gpu = assignment
                    with self.lock:
                        self.execution_clients[key] = comfy
                    self.update(key, gpu_index=gpu['index'], gpu_name=gpu['name'])
                self.check(key)
                self.update(key, status='running', started_at=time.time(), message='检查克隆模型和节点')
                data = self.get(key)['request']
                comfy.ensure_running()
                if directory == OUTPUT_DIR:
                    release_image_models(directory, comfy)
                else:
                    release_image_models(directory, comfy, include_auxiliary=False)
                video, pictures = self.prepare_files(key, data)
                graph = build(data, video, pictures, key)
                comfy.prepare_h3_models(graph, lambda p, m: self.update(key, message=m),
                                        lambda: self.get(key).get('cancel_requested', False))
                self.prepare_models(graph, lambda p, m: self.update(key, message=m), lambda: self.check(key))
                # 下载模型后重取枚举；避免后端首次扫描时尚无新模型。
                report = inspect(graph, comfy._get_json('/object_info', timeout=120))
                if not report['ok']:
                    raise ValueError('克隆依赖未齐全：' + json.dumps(report, ensure_ascii=False))
                folder = self.root / key
                folder.mkdir(exist_ok=True)
                (folder / 'workflow.json').write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding='utf-8')
                self.check(key)
                comfy._ensure_generation_budget()
                client_id = uuid.uuid4().hex
                try:
                    from .comfy_progress import ProgressObserver
                    observer = ProgressObserver(comfy.base_url.replace('http', 'ws', 1) + '/ws?clientId=' + client_id,
                                                lambda p, m: self.update(key, progress=p, message=m))
                except (OSError, TimeoutError):
                    pass
                response = comfy._post_json('/prompt', json.dumps({'prompt': graph, 'client_id': client_id}).encode())
                prompt_id = response.get('prompt_id')
                if not prompt_id or response.get('node_errors'):
                    raise RuntimeError('后端拒绝克隆工作流：' + json.dumps(response, ensure_ascii=False))
                self.update(key, prompt_id=prompt_id, message='SAM跟踪与H3克隆生成中')
                if observer:
                    observer.prompt_id = prompt_id
                deadline, missing_since = time.monotonic() + 6 * 3600, None
                while time.monotonic() < deadline:
                    task = self.get(key)
                    try:
                        history = comfy._get_json('/history/' + prompt_id, timeout=30).get(prompt_id)
                        queue = comfy._get_json('/queue')
                    except OSError as exc:
                        if comfy.probe().get('state') == 'offline':
                            raise RuntimeError('生成后端已退出，请启动服务后重新提交') from exc
                        self.update(key, message='正在恢复与生成后端的连接')
                        time.sleep(2)
                        continue
                    present = any(item[1] == prompt_id for name in ('queue_running', 'queue_pending') for item in queue.get(name, []))
                    if task['cancel_requested']:
                        if present:
                            comfy.cancel_prompt(prompt_id)
                        else:
                            raise Canceled('后端已停止，任务已取消')
                    elif history:
                        (folder / 'history.json').write_text(json.dumps(history, ensure_ascii=False), encoding='utf-8')
                        status = history.get('status', {})
                        if status.get('status_str') != 'success' or not status.get('completed'):
                            errors = [message[1] for message in status.get('messages', []) if message[0] == 'execution_error']
                            detail = errors[-1] if errors else {}
                            raise RuntimeError('克隆执行失败：' + str(detail.get('exception_message', status.get('status_str', '未知错误'))))
                        output = (self.result_file(history, graph, folder, comfy.output_directory)
                                  if assignment else self.result_file(history, graph, folder))
                        from .clone_center import probe
                        media = probe(output)
                        published = self.publish_work(key, output, media)
                        self.update(key, status='done', progress=100, message='生成完成', completed_at=time.time(),
                                    result={'video': f'/api/clone/openjutsu/tasks/{key}/media', 'output': published, **media})
                        mark_video_models(directory)
                        if data.get('upscale') and data['mode'] != 'mask':
                            self.request_upscale(key)
                        return
                    if not present and not history:
                        missing_since = missing_since or time.monotonic()
                        if time.monotonic() - missing_since > 60:
                            raise RuntimeError('后端队列与历史中均无该任务，请重新提交')
                    else:
                        missing_since = None
                    time.sleep(1)
                self.update(key, message='任务超时，正在确认后端停止')
                # 确认精确prompt已退队后才释放GPU锁，避免后续辅助模型与它并发。
                while True:
                    try:
                        comfy.cancel_prompt(prompt_id)
                        queue = comfy._get_json('/queue')
                        if not any(item[1] == prompt_id for name in ('queue_running', 'queue_pending') for item in queue.get(name, [])):
                            break
                    except OSError:
                        if comfy.probe().get('state') == 'offline':
                            break
                    time.sleep(2)
                raise TimeoutError('克隆任务执行超时，后端已停止')
        except InterruptedError as exc:
            self.update(key, status='canceled', message=str(exc), completed_at=time.time())
        except Exception as exc:
            self.update(key, status='error', message=str(exc), completed_at=time.time())
        finally:
            if observer:
                observer.close()
            finish_video(OUTPUT_DIR, key)
            with self.lock:
                self.execution_clients.pop(key, None)
                self.futures.pop(key, None)

    def publish_work(self, key, output, media):
        task = self.get(key)
        if task['kind'] == 'mask':
            return None
        previous = task.get('result', {}).get('output')
        if previous:
            return previous
        from .library import WorkItem
        data = task['request']
        target = WEB_OUTPUT_DIR / f'clone-{key}.mp4'
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(output, target)
        url = '/outputs/' + target.name
        self.clone.jobs._library.add(WorkItem(
            id=key, output=url, filename=target.name, prompt=data.get('change_to') or '角色与动作克隆',
            resolution=f"{media['width']}x{media['height']}", duration=media['duration'], steps=data['steps'], seed=data['seed'],
            mode='openjutsu', first_frame=None, last_frame=None,
            reference_images=[f"/api/clone/assets/{p['id']}/media" for p in data['pictures']],
            reference_videos=[f"/api/clone/assets/{data['source_id']}/media"], reference_audios=[],
            created_at=task['created_at'], completed_at=time.time(), elapsed_seconds=time.time()-task.get('started_at', task['created_at']),
            prompt_plan={'engine': 'openjutsu', 'clone_task_id': key, 'clone_request': data}))
        self.update(key, result={**task.get('result', {}), 'output': url})
        return url

    def request_upscale(self, key):
        with self.lock:
            task = self.get(key)
            if task['status'] != 'done' or task['kind'] == 'mask':
                raise ValueError('请先完成克隆视频生成')
            if task.get('upscale_status') == 'running':
                return task
            if task.get('result', {}).get('upscaled_video'):
                return task
            self.update(key, upscale_status='running', upscale_error='', upscale_started_at=time.time())
            self.upscale_executor.submit(self.run_upscale, key)
            return self.get(key)

    def run_upscale(self, key):
        try:
            from .upscale_task import upscale_saved_video
            from .clone_center import probe
            task = self.get(key)
            output = task['result'].get('output')
            if not output and task.get('engine') == 'legacy':
                output = task['result'].get('original_video') or task['result'].get('video')
            output = output or self.publish_work(key, self.root/key/'result.mp4', task['result'])
            filename = output.removeprefix('/outputs/')
            if not output.startswith('/outputs/') or Path(filename).name != filename or any(c in filename for c in '/\\:'):
                raise ValueError('克隆原片路径无效')
            # 原超分入口负责读取全局引擎配置、GPU锁和模型释放；此处不再套GPU锁。
            target = upscale_saved_video(filename)
            if target.parent.resolve() != WEB_OUTPUT_DIR.resolve() or not target.is_file():
                raise ValueError('超分输出路径无效')
            metadata = probe(target)
            result = {**self.get(key)['result'], 'upscaled_video': '/outputs/'+target.name,
                      'upscaled_width': metadata['width'], 'upscaled_height': metadata['height']}
            self.update(key, result=result, upscale_status='done', upscale_completed_at=time.time(), upscale_error='')
        except Exception as exc:
            self.update(key, upscale_status='failed', upscale_error=str(exc), upscale_completed_at=time.time())

    def source_clip(self, key):
        from .clone_center import asset_reference_clip
        task = self.get(key)
        data = task['request']
        if task.get('engine') == 'legacy':
            candidates = [self.clone.folder(key)/'clip.mp4']
            if data.get('depth_id'):
                candidates.append(self.clone.folder(data['depth_id'])/'clip.mp4')
            for candidate in candidates:
                if candidate.is_file():
                    return candidate
            if not data.get('source_id') and data.get('depth_id'):
                data = self.clone.get(data['depth_id'])['request']
            return asset_reference_clip(self.clone, data['source_id'], data['start'], data['end'])
        return asset_reference_clip(self.clone, data['source_id'], data['start'], data['start']+data['length'])

    def variant_file(self, key, variant):
        task = self.get(key)
        if task['status'] != 'done':
            raise ValueError('成片尚未生成')
        if variant == 'original':
            if task.get('engine') != 'legacy':
                target = self.root/key/'result.mp4'
            else:
                output = task.get('result', {}).get('original_video') or task.get('result', {}).get('video', '')
                name = output.removeprefix('/outputs/')
                if not output.startswith('/outputs/') or not name or Path(name).name != name or any(c in name for c in '/\\:'):
                    raise ValueError('成片路径无效')
                target = WEB_OUTPUT_DIR/name
        elif variant == 'upscaled':
            output = task.get('result', {}).get('upscaled_video', '')
            name = output.removeprefix('/outputs/')
            if not output.startswith('/outputs/') or not name or Path(name).name != name or any(c in name for c in '/\\:'):
                raise ValueError('超分视频尚未生成')
            target = WEB_OUTPUT_DIR/name
        else:
            raise ValueError('视频版本无效')
        if not target.is_file():
            raise ValueError('成片文件不存在')
        return target

    @staticmethod
    def prepare_models(graph, emit, check):
        from .clone_depth_runtime import download_verified
        manifest = json.loads((ROOT_DIR / 'scripts/openjutsu-models.json').read_text(encoding='utf-8'))
        required = []
        for node in graph.values():
            from .openjutsu_workflow import MODEL_INPUTS
            spec = MODEL_INPUTS.get(node['class_type'])
            if spec:
                name, folder = spec
                relative = folder + '/' + str(node['inputs'].get(name, ''))
                if relative in manifest['models']:
                    required.append(relative)
            if node['class_type'] == 'H3FaceTrackCrop':
                required.extend(name for name in manifest['models'] if name.startswith(('ultralytics/', 'insightface/models/')))
        if os.name != 'nt' and os.environ.get('MINIMAX_MANAGED_NODE') == '1':
            from .linux_native import prepare_managed_clone_models
            prepare_managed_clone_models(ROOT_DIR, COMFY_DIR, set(required), manifest, emit, check)
            return
        for relative in set(required):
            check()
            def canceled():
                check()
                return False
            download_verified(manifest['models'][relative]['urls'], COMFY_DIR / 'models' / relative,
                              manifest['models'][relative], emit, canceled)

    @staticmethod
    def result_file(history, graph, folder, output_directory=None):
        # 只认本prompt最终输出节点，禁止按全局最新文件或中间片段推断结果。
        output_directory = COMFY_OUTPUT_DIR if output_directory is None else output_directory
        finals = [key for key, n in graph.items() if n['class_type'] == 'MiniMaxH3ChainAssemble'
                  or n['class_type'] == 'VHS_VideoCombine' and n['inputs'].get('save_output')]
        for key in finals:
            record = history.get('outputs', {}).get(key, {})
            for items in record.values():
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict) or item.get('type') != 'output':
                        continue
                    name = item.get('filename', '')
                    if Path(name).suffix.lower() not in ('.mp4', '.webm', '.mov'):
                        continue
                    source = (output_directory / item.get('subfolder', '') / name).resolve()
                    if not source.is_relative_to(output_directory.resolve()) or not source.is_file():
                        raise ValueError('后端成片路径无效或文件缺失')
                    target = folder / 'result.mp4'
                    shutil.copy2(source, target)
                    return target
        raise ValueError('任务已执行，但最终节点没有登记视频输出')


def install_routes(app, clone, comfy):
    manager = OpenjutsuManager(clone, comfy)
    router = APIRouter(prefix='/api/clone/openjutsu')

    def action(fn):
        try:
            return fn()
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.get('/config')
    def config():
        return {'engine': 'openjutsu', 'modes': list(KINDS), 'defaults': DEFAULTS, 'comfy_min_version': '0.43.0'}

    @router.get('/tasks')
    def tasks():
        return JSONResponse({'items': manager.list_tasks()}, headers={'Cache-Control': 'no-store'})

    @router.post('/tasks')
    def submit(data: dict):
        return action(lambda: manager.submit(data))

    @router.get('/tasks/{key}')
    def task(key: str):
        return action(lambda: manager.get(key))

    @router.delete('/tasks/{key}')
    def cancel(key: str):
        return action(lambda: manager.cancel(key))

    @router.post('/tasks/{key}/upscale')
    def upscale(key: str):
        return action(lambda: manager.request_upscale(key))

    @router.get('/tasks/{key}/source')
    def source(key: str):
        return FileResponse(action(lambda: manager.source_clip(key)), media_type='video/mp4')

    @router.get('/tasks/{key}/comparison')
    def comparison(key: str, variant: str = 'original'):
        generated = action(lambda: manager.variant_file(key, variant))
        source = action(lambda: manager.source_clip(key))
        from .clone_compare_export import export_comparison
        from .clone_depth_runtime import find_tool
        from .process_lock import InterProcessLock
        destination = manager.root/key/f'comparison-{variant}.mp4'
        with InterProcessLock(destination.with_suffix('.lock'), 600):
            if not destination.is_file() or destination.stat().st_mtime_ns < max(source.stat().st_mtime_ns, generated.stat().st_mtime_ns):
                export_comparison(source, generated, destination, Path(find_tool(ROOT_DIR, 'ffmpeg')), Path(find_tool(ROOT_DIR, 'ffprobe')))
        return FileResponse(destination, media_type='video/mp4', filename=f'clone-comparison-{key}-{variant}.mp4')

    @router.get('/tasks/{key}/media')
    def media(key: str):
        task = action(lambda: manager.get(key))
        if task['status'] != 'done':
            raise HTTPException(404, '成片尚未生成')
        return FileResponse(action(lambda: manager.variant_file(key, 'original')), media_type='video/mp4', filename=f'clone-{key}.mp4')

    @router.get('/tasks/{key}/thumbnail')
    def thumbnail(key: str):
        task = action(lambda: manager.get(key))
        if task['status'] != 'done':
            raise HTTPException(404, '成片缩略图尚未生成')
        try:
            source = manager.variant_file(key, 'original')
        except ValueError as exc:
            raise HTTPException(404, '成片缩略图尚未生成') from exc
        from .thumbnails import video_thumbnail
        try:
            image = video_thumbnail(source)
        except (OSError, RuntimeError) as exc:
            raise HTTPException(503, '缩略图暂不可用') from exc
        return FileResponse(image, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=3600'})

    app.include_router(router)
    return manager
