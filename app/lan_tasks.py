"""以稳定任务 ID 协调本机及空闲节点，执行与归档分开，完成状态晚于归档校验。"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import unquote
import threading

from fastapi import HTTPException
from .lan_storage import file_digest

LOG = logging.getLogger(__name__)
FINAL = {'done', 'completed', 'succeeded', 'failed', 'error', 'canceled', 'cancelled'}
SUCCESS = {'done', 'completed', 'succeeded'}
ADAPTERS = {
    'video': ('/api/generate', '/api/jobs/'),
    'image': ('/api/image-studio/jobs', '/api/image-studio/jobs/'),
    'image-edit': ('/api/image-studio/local-edits', '/api/image-studio/jobs/'),
    'clone': ('/api/clone/tasks/generate', '/api/clone/tasks/'),
    'upscale': ('/api/upscale', '/api/upscale/'),
}
GENERATION_API_KINDS = {'video', 'image'}
DISPLAY_FIELDS = frozenset(('mode', 'prompt', 'user_brief', 'prompt_plan', 'resolution', 'duration', 'steps', 'seed',
                           'workflow_id', 'model', 'size', 'optimize_prompt', 'transparent', 'filename'))
RESULT_FIELDS = DISPLAY_FIELDS | frozenset(('status', 'phase', 'message', 'progress', 'percent', 'error', 'started_at',
    'completed_at', 'finished_at', 'elapsed_seconds', 'run_seconds', 'running_at', 'sampling_timing', 'model_preparation',
    'requested_resolution', 'resolution_adjustment', 'workflow', 'raw_prompt', 'optimized_prompt', 'prompt_optimizer',
    'total', 'completed', 'generation_mode', 'reference_count', 'name', 'acceleration_mode', 'reference_model'))
IMAGE_FIELDS = frozenset(('model', 'requested_model', 'width', 'height', 'size', 'resolution', 'steps', 'seed', 'prompt',
    'raw_prompt', 'optimized_prompt', 'transparent', 'workflow', 'created_at', 'generation_mode', 'prompt_optimizer'))
CLONE_FIELDS = frozenset(('input_mode', 'reference_mode', 'reference_type', 'source_id', 'depth_id', 'analysis_id', 'region_id',
    'start', 'end', 'prompt', 'user_prompt', 'people', 'reference_images', 'reference_videos', 'reference_audios',
    'reference_bindings', 'background_id', 'resolution', 'steps', 'seed', 'workflow_id', 'upscale', 'generation_goal',
    'prepare_prompt', 'auto_prompt', 'material_manifest', 'input_contract'))


class LanTaskBroker:
    def __init__(self, runtime):
        self.runtime = runtime
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread = None
        self.pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix='lan-task')
        self.pending = {}
        self.allocation = None

    def create(self, kind, payload, owner):
        payload = self.runtime.archive_inputs(payload, kind)
        identifier = payload.get('request_id') or payload.get('extra_body', {}).get('request_id') or str(uuid.uuid4())
        if kind.startswith('image'):
            identifier = identifier.replace('-', '')
        with self.lock:
            if kind == 'upscale':
                if payload.get('return_to_client'):
                    if not payload.get('material_sha256'):
                        raise HTTPException(400, '取回本机的超分任务需要本机原片')
                    if not isinstance(identifier, str) or str(uuid.UUID(identifier)) != identifier:
                        raise HTTPException(400, '超分请求编号无效')
                work, source = self.runtime.upscale_source(payload)
                material = self.runtime.storage.material(payload['material_sha256']) if payload.get('material_sha256') else None
                payload['filename'] = work['filename'] if work else material['filename'] if material else source.name
                if work:
                    payload['work_id'] = work['id']
            previous = self.runtime.store.get('tasks', identifier)
            if previous:
                if previous['owner_id'] != owner['device_id'] or previous['payload'] != payload:
                    raise ValueError('请求 ID 已用于其他任务')
                return self.present(previous)
            now = time.time()
            record = {**{key: copy.deepcopy(value) for key, value in payload.items() if key in DISPLAY_FIELDS}, 'id': identifier, 'kind': kind, 'lan': True, 'status': 'queued',
                      'phase': 'queued', 'message': '等待空闲算力节点', 'created_at': now, 'updated_at': now,
                      'owner_id': owner['device_id'], 'device_name': owner['device_name'],
                      'user_name': owner['user_name'], 'progress': 0, 'output': None, 'images': [],
                      'total': payload.get('n', 1), 'completed': 0, 'payload': copy.deepcopy(payload),
                      'node': None, 'cancel_requested': False}
            if kind == 'clone':
                record['request'] = {key: copy.deepcopy(value) for key, value in payload.items() if key in CLONE_FIELDS}
            self.runtime.store.save('tasks', identifier, record)
            return self.present(record)

    def present(self, row, upscales=None):
        item = {key: value for key, value in row.items() if key not in {'payload', 'node'}}
        if row['kind'] == 'video' and row['status'] in SUCCESS:
            work = self.video_work(row)
            storage = self.runtime.storage
            if work and not item.get('execution_task_id'):
                item['execution_task_id'] = work.get('source_job_id')
            item['output_available'] = bool(work and storage.work_file(work))
            self.attach_video_upscale(item, self.video_upscales() if upscales is None else upscales)
            if not item.get('acceleration_mode') and row.get('node') and not row['node']['base_url']:
                worker = self.runtime.store.get('workers', row['id'])
                if worker:
                    item['acceleration_mode'] = worker['record'].get('acceleration_mode')
        if row['kind'] == 'clone':
            item['kind'] = 'generate'
        if row['kind'] == 'upscale':
            item['task_id'] = row['id']
            item['source_work_id'] = row['payload'].get('work_id')
            if row['payload'].get('return_to_client'):
                item['return_to_client'] = True
            elif row['payload'].get('request_local_copy'):
                item['delivery_ack'] = '/api/lan/upscale/received/' + row['id']
        if row['status'] == 'queued':
            queue = [task for task in self.runtime.store.rows('tasks') if task['status'] == 'queued']
            queue.sort(key=lambda task: task['created_at'])
            if not row['node'] and self.runtime.config.cluster_only:
                item['message'] = '等待可执行此任务的空闲集群算力节点'
            item['jobs_ahead'] = next((i for i, task in enumerate(queue) if task['id'] == row['id']), 0)
        return item

    def video_upscales(self):
        links = {}
        for row in self.runtime.store.rows('tasks'):
            if row['kind'] != 'upscale' or row.get('cancel_requested'):
                continue
            payload = row['payload']
            if payload.get('material_sha256'):
                continue
            source = payload.get('work_id') or payload.get('filename')
            if source and (source not in links or row['created_at'] > links[source]['created_at']):
                links[source] = row
        return links

    @staticmethod
    def attach_video_upscale(item, links):
        if item.get('status') not in SUCCESS:
            return
        output = item.get('output') or ''
        work = (item.get('works') or [{}])[0]
        source = work.get('id') or (unquote(output.removeprefix('/outputs/')) if output.startswith('/outputs/') else '')
        match = links.get(source)
        if not match or match['status'] in {'canceled', 'cancelled'}:
            return
        candidate = {name: match[name] for name in ('status', 'output', 'error') if name in match}
        if match.get('name'):
            candidate['filename'] = match['name']
        item['upscale'] = candidate
        item['updated_at'] = max(item.get('updated_at') or 0, match['updated_at'])

    def rows(self, kind=None):
        upscales = self.video_upscales() if kind in {None, 'video'} else {}
        return [self.present(row, upscales) for row in self.runtime.store.rows('tasks') if kind is None or row['kind'] == kind]

    def video_work(self, row):
        works = row.get('works') or []
        return self.runtime.store.get('works', works[0]['id']) if works else None

    def clear_abnormal_videos(self, owner_id=None):
        store = self.runtime.store
        deleted = []
        with self.lock:
            for row in store.rows('tasks'):
                if row['kind'] != 'video' or row['status'] not in FINAL or owner_id and row['owner_id'] != owner_id:
                    continue
                work = self.video_work(row)
                if work and self.runtime.storage.work_file(work):
                    continue
                store.delete('tasks', row['id'])
                deleted.append(row['id'])
        return deleted

    def cancel(self, identifier):
        with self.lock:
            row = self.runtime.store.get('tasks', identifier)
            if row is None:
                raise HTTPException(404, '任务不存在')
            if row['status'] not in FINAL:
                if row['kind']=='upscale' and row['payload'].get('return_to_client'):
                    self.private_upscale_path(identifier).unlink(missing_ok=True)
                row['cancel_requested'] = True
                if not row['node']:
                    row.update(status='canceled', message='已取消排队', updated_at=time.time())
                self.runtime.store.save('tasks', identifier, row)
            return self.present(row)

    def worker_submit(self, request):
        runtime = self.runtime
        identifier, kind = request['id'], request['kind']
        fingerprint = hashlib.sha256(json.dumps([kind, request['owner_id'], request['payload']], sort_keys=True).encode()).hexdigest()
        with runtime.execution_lock:
            previous = runtime.store.get('workers', identifier)
            if previous:
                if previous['owner_id'] != request['owner_id'] or not previous.get('canceled_before_submit') and previous.get('fingerprint') != fingerprint:
                    raise HTTPException(409, '任务 ID 已用于其他生成请求')
                return previous
            if runtime.config.cluster_only:
                raise HTTPException(409, '服务器本机已停用任务执行')
            if runtime.busy() or (request.get('owner_id') != runtime.config.data['device_id'] and runtime.own_pending()):
                raise HTTPException(409, '本机正在处理自己的任务，暂不接单')
            packed = {**request['payload'], 'request_id': identifier} if kind == 'upscale' else request['payload']
            payload = runtime.unpack(packed, kind)
            if kind == 'video':
                payload['request_id'] = identifier
            raw = runtime.local_request(ADAPTERS[kind][0], payload)
            record = {'id': identifier, 'kind': kind, 'raw_id': raw.get('id') or raw['task_id'], 'owner_id': request['owner_id'],
                      'record': raw, 'confirmed': False, 'fingerprint': fingerprint}
            if kind == 'upscale':
                record.update(temporary_source=payload['filename'], filename=packed.get('filename'), created_at=time.time(),
                              return_to_client=bool(payload.get('return_to_client')))
            runtime.store.save('workers', identifier, record)
            return record

    def worker_status(self, identifier, *, resume_upscale=True):
        row = self.runtime.store.get('workers', identifier)
        if row is None:
            return None
        if row.get('confirmed') or row.get('canceled_before_submit'):
            return row
        try:
            raw = self.runtime.local_request(ADAPTERS[row['kind']][1] + row['raw_id'], method='GET')
        except HTTPException as exc:
            if row['kind'] != 'upscale' or exc.status_code != 404:
                raise
            if resume_upscale and not self.runtime.config.cluster_only:
                raw = self.runtime.local_request(ADAPTERS['upscale'][0], {'filename': row['temporary_source']})
                row['raw_id'] = raw['task_id']
            else:
                raw = {'status': 'failed'}
        row['record'] = raw
        self.runtime.store.save('workers', identifier, row)
        return row

    @staticmethod
    def media_paths(row):
        if row.get('media_paths'):
            return row['media_paths']
        raw = row['record']
        if row['kind'].startswith('image'):
            return [image.get('url') or f"/api/image-studio/images/{image['id']}/file" for image in raw.get('images', [])]
        output = raw.get('output') or raw.get('result', {}).get('original_video') or raw.get('result', {}).get('video')
        paths = [output] if output else []
        upscale = raw.get('upscale') or {}
        variant = upscale.get('output') if upscale.get('status') == 'done' else raw.get('result', {}).get('upscaled_video')
        if variant and variant not in paths:
            paths.append(variant)
        return paths

    def private_upscale_path(self, identifier):
        return self.runtime.root / 'outputs/lan-upscale-results' / f'{identifier}.mp4'

    @staticmethod
    def private_upscale_work(identifier, node_output, destination):
        return {'id': identifier, 'sha256': file_digest(destination), 'size': destination.stat().st_size,
                'filename': Path(node_output).name, 'output': f'/api/lan/upscale/results/{identifier}.mp4'}

    def collect(self, row, worker):
        runtime = self.runtime
        paths = self.media_paths(worker)
        if not paths:
            raise ValueError('执行节点尚未返回完整作品')
        works = []
        private = row['kind'] == 'upscale' and row['payload'].get('return_to_client')
        destination = self.private_upscale_path(row['id']) if private else None
        for index, path in enumerate(paths):
            if private and destination.is_file():
                works.append(self.private_upscale_work(row['id'], path, destination))
                continue
            work_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{row['id']}:{index}").hex
            saved = runtime.store.get('works', work_id)
            if saved and Path(saved['local_path']).is_file() and file_digest(saved['local_path']) == saved['sha256']:
                works.append(saved)
                continue
            suffix = '.png' if row['kind'].startswith('image') else Path(path).suffix or '.mp4'
            cache = runtime.root / 'outputs/lan-transfers'
            cache.mkdir(parents=True, exist_ok=True)
            staged = cache / f"{row['id']}-{index}{suffix}"
            if row['node'].get('generation_api'):
                from .lan import url_path
                media_path = url_path(path)
            else:
                media_path = f"/api/lan/worker/media/{row['id']}/{index}"
            runtime.download(row['node'], media_path, staged)
            image = worker['record'].get('images', [{}] * len(paths))[index] if row['kind'].startswith('image') else {}
            with self.lock if row['kind'] == 'upscale' else nullcontext():
                if row['kind'] == 'upscale' and runtime.store.get('tasks', row['id'])['cancel_requested']:
                    staged.unlink()
                    return []
                if private:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    staged.replace(destination)
                    works.append(self.private_upscale_work(row['id'], path, destination))
                    continue
                work = runtime.storage.publish(staged, {**{key: value for key, value in image.items() if key in IMAGE_FIELDS}, 'id': work_id,
                    'job_id': row['id'], 'media_type': 'image' if row['kind'].startswith('image') else 'video',
                    'source_image_id': image.get('id'), 'source_job_id': worker['raw_id'],
                    'source_filename': Path(path).name, 'source_node': row['node']['base_url'],
                    'task_kind': row['kind'],
                    'isUpscaleVariant': row['kind'] == 'upscale' or index > 0 and not row['kind'].startswith('image'),
                    'owner_id': row['owner_id'], 'device_name': row['device_name'], 'user_name': row['user_name'],
                    'prompt': worker['record'].get('optimized_prompt') or row.get('prompt', ''),
                    'created_at': row['created_at'], 'duration': row.get('duration', 0)})
            staged.unlink()
            works.append(work)
        # 执行端逐件核对 SHA 后才删除；归档失败时不会发送确认。
        if row['node'].get('base_url') and not row['node'].get('generation_api'):
            runtime.rpc(row['node'], '/api/lan/worker/confirm/' + row['id'],
                        {'files': [{'sha256': work['sha256'], 'size': work['size']} for work in works],
                         'awaiting_requester': bool(private or row['payload'].get('request_local_copy'))})
        elif row['kind'] == 'upscale':
            (runtime.storage.output_dir / worker['temporary_source']).unlink(missing_ok=True)
        return works

    def generation_api_task(self, row):
        runtime = self.runtime
        node, identifier, kind = row['node'], row['id'], row['kind']
        submit_path, status_prefix = ADAPTERS[kind]
        remote_id = node.get('remote_id')
        if node.get('submission_started'):
            # 旧版节点可能忽略 request_id。收到响应后始终使用节点返回的 ID。
            status_path = status_prefix + (remote_id or identifier)
            try:
                raw = runtime.rpc(node, status_path, method='GET')
            except HTTPException as exc:
                if exc.status_code != 404 or remote_id:
                    raise
                raw = {'status': 'failed' if kind == 'image' else 'error',
                       'error': '云节点提交结果未确认，请在节点上查看任务记录'}
            if row['cancel_requested'] and raw['status'] not in FINAL:
                if kind == 'image':
                    raw = runtime.rpc(node, status_path + '/cancel', {})
                else:
                    raw = runtime.rpc(node, status_path, method='DELETE')
        elif row['cancel_requested']:
            raw = {'status': 'canceled', 'message': '接收前已取消'}
        else:
            payload = runtime.pack(row['payload'], kind)
            with self.lock:
                current = runtime.store.get('tasks', identifier)
                row['cancel_requested'] = current['cancel_requested']
                if row['cancel_requested']:
                    return {'kind': kind, 'raw_id': identifier,
                            'record': {'status': 'canceled', 'message': '接收前已取消'}}
                # 请求发出后本地可能断线或重启，保存提交状态以免再次生成。
                node['submission_started'] = True
                runtime.store.save('tasks', identifier, row)
            try:
                raw = runtime.rpc(node, submit_path, {**payload, 'request_id': identifier})
            except HTTPException as exc:
                if exc.status_code not in {400, 401, 403, 404, 405, 413, 415, 422}:
                    raise
                raw = {'status': 'failed' if kind == 'image' else 'error', 'error': str(exc.detail)}
            remote_id = raw.get('id')
            if remote_id:
                with self.lock:
                    row['cancel_requested'] = runtime.store.get('tasks', identifier)['cancel_requested']
                    node['remote_id'] = remote_id
                    runtime.store.save('tasks', identifier, row)
        return {'kind': kind, 'raw_id': remote_id or raw.get('id', identifier), 'record': raw}

    def collaboration_task(self, row):
        runtime = self.runtime
        node, identifier = row['node'], row['id']
        cancel_path = '/api/lan/worker/cancel/' + identifier
        identity = {'kind': row['kind'], 'owner_id': row['owner_id']}
        if row['kind'] == 'upscale' and row['cancel_requested']:
            return runtime.rpc(node, cancel_path, identity)
        worker = runtime.rpc(node, '/api/lan/worker/task/' + identifier, method='GET')
        if row['cancel_requested'] and (worker is None or worker['record']['status'] not in FINAL):
            return runtime.rpc(node, cancel_path, identity)
        if worker is None:
            return runtime.rpc(node, '/api/lan/worker/submit', {
                'id': identifier, **identity, 'payload': runtime.pack(row['payload'], row['kind'])})
        return worker

    def allocate(self, rows):
        runtime = self.runtime
        reserved = {task['node']['base_url'] for task in rows if task['node']}
        available = []
        waiting = [task for task in rows if not task['node']]

        def accepts(node, task):
            if node.get('archive_only') and not task['payload'].get('return_to_client'):
                return False
            if node['generation_api'] and task['kind'] not in GENERATION_API_KINDS:
                return False
            return bool(node['base_url']) or not (task['kind'] == 'upscale' and task['payload'].get('material_sha256'))

        nodes = runtime.execution_nodes()
        if any(task['kind']=='upscale' and task['payload'].get('return_to_client') for task in waiting):
            nodes = runtime.upscale_execution_nodes(nodes)
        for node in nodes:
            if node['base_url'] in reserved:
                continue
            info = runtime.node_info(node)
            generation_api = info.get('generation_api', False)
            if info.get('compute_enabled') and not info.get('busy'):
                candidate = {**node, 'device_id': info.get('device_id'), 'generation_api': generation_api}
                index = next((i for i, task in enumerate(waiting) if accepts(candidate, task)), None)
                if index is None:
                    continue
                available.append(candidate)
                waiting.pop(index)
                if not waiting:
                    break
        with self.lock:
            for row in rows:
                if row['node'] or not available:
                    continue
                current = runtime.store.get('tasks', row['id'])
                if not current or current['node'] or current['status'] in FINAL or current['cancel_requested']:
                    continue
                for index, node in enumerate(available):
                    if not accepts(node, current):
                        continue
                    current['node'] = available.pop(index)
                    runtime.store.save('tasks', row['id'], current)
                    break

    def sync(self, identifier):
        runtime = self.runtime
        row = runtime.store.get('tasks', identifier)
        try:
            node = row['node']
            row['cancel_requested'] = runtime.store.get('tasks', identifier)['cancel_requested']
            worker = self.generation_api_task(row) if node.get('generation_api') else self.collaboration_task(row)
            if worker:
                raw = worker['record']
                metadata = {key: row[key] for key in ('id', 'kind', 'lan', 'owner_id', 'device_name', 'user_name',
                                                     'payload', 'node', 'created_at', 'cancel_requested')}
                if row['kind'] == 'video':
                    from .lan import ASSET_FIELDS
                    if raw_id := worker.get('raw_id'):
                        metadata['execution_task_id'] = raw_id
                    metadata.update({key: row['payload'][key] for key in ASSET_FIELDS if key in row['payload']})
                if row['kind'] == 'clone':
                    metadata['request'] = row['request']
                if row['kind'] == 'image':
                    metadata['references'] = [{'url': f"/api/image-studio/jobs/{row['id']}/references/{index}",
                                                'name': Path(value).name} for index, value in enumerate(row['payload'].get('image', []))]
                safe = {key: value for key, value in raw.items() if key in RESULT_FIELDS}
                if raw.get('upscale'):
                    safe['upscale'] = {key: value for key, value in raw['upscale'].items() if key in {'status', 'output', 'error', 'filename'}}
                row.update(safe, **metadata, execution_device=node.get('device_name', '本机'))
                row['phase'] = raw.get('phase') or raw['status']
                if raw['status'] in SUCCESS or row['kind'].startswith('image') and raw['status'] in FINAL and raw.get('images'):
                    if (raw.get('upscale') or {}).get('status') in {'queued', 'running'}:
                        # 原片已生成；执行端保留的采样计时已到期，继续下发会被显示为“合成保存”超时。
                        row.update(status='running', phase='upscale', message='等待自动超分完成后统一保存作品',
                                   sampling_timing=None)
                        runtime.store.save('tasks', identifier, row)
                        return
                    works = self.collect(row, worker)
                    if row['kind'] == 'upscale':
                        with self.lock:
                            if runtime.store.get('tasks', identifier)['cancel_requested']:
                                return
                            row.update(status='done', phase='done', output=works[0]['output'], works=works,
                                       name=works[0]['filename'], completed_at=time.time(), updated_at=time.time(), message='作品已保存并校验')
                            runtime.store.save('tasks', identifier, row)
                        return
                    completed_status = ('completed' if row['kind'].startswith('image') else 'done') if raw['status'] in SUCCESS else raw['status']
                    row.update(status=completed_status, phase=completed_status,
                               output=works[0]['output'], completed_at=time.time(), message='作品已保存并校验',
                               images=works if row['kind'].startswith('image') else [], works=works)
                    if row['kind'].startswith('image'):
                        row['completed'] = len(works)
                    row['name'] = works[0]['filename']
                    if row['kind'] == 'clone':
                        row['result'] = {'video': works[0]['output'], 'original_video': works[0]['output']}
                    if len(works) > 1 and not row['kind'].startswith('image'):
                        row['upscale'] = {'status': 'done', 'output': works[1]['output'], 'filename': works[1]['filename']}
                        if row['kind'] == 'clone':
                            row['result']['upscaled_video'] = works[1]['output']
                    elif (row.get('upscale') or {}).get('status') == 'done':
                        row['upscale'] = {'status': 'done', 'output': works[0]['output'], 'filename': works[0]['filename']}
            row['updated_at'] = time.time()
            with self.lock:
                row['cancel_requested'] = runtime.store.get('tasks', identifier)['cancel_requested']
                runtime.store.save('tasks', identifier, row)
        except HTTPException as exc:
            if exc.status_code == 409 and row['status'] == 'queued' and not node.get('submission_started'):
                row['node'] = None
                runtime.store.save('tasks', identifier, row)
            elif exc.status_code in {400, 422}:
                row.update(status='failed' if row['kind'].startswith('image') else 'error', error=str(exc.detail))
                runtime.store.save('tasks', identifier, row)
            else:
                LOG.info('局域网任务 %s 等待节点恢复：%s', identifier, exc.detail)
        except (OSError, ValueError) as exc:
            LOG.info('局域网任务 %s 等待同步或保存重试：%s', identifier, exc)

    def notify_delivery(self, task):
        try:
            self.runtime.rpc(task['node'], '/api/lan/worker/confirm/' + task['id'], {
                'requester_received': True,
                'files': [{'size': work['size'], 'sha256': work['sha256']} for work in task['works']],
            }, timeout=5)
        except (HTTPException, OSError, ValueError):
            task['notice_retry_at'] = time.time() + 15
        else:
            task['delivery_notice_pending'] = False
        self.runtime.store.save('tasks', task['id'], task)

    def tick(self):
        self.runtime.retention.sweep()
        if self.runtime.worker_key:
            return
        self.runtime.direct.tick()
        tasks = self.runtime.store.rows('tasks')
        for task in tasks:
            if task.get('delivery_notice_pending') and task.get('notice_retry_at', 0) <= time.time():
                key = 'receipt:' + task['id']
                if key not in self.pending or self.pending[key].done():
                    self.pending[key] = self.pool.submit(self.notify_delivery, task)
        if self.runtime.config.data['server']:
            return
        rows = [row for row in tasks if row['status'] not in FINAL]
        own = self.runtime.config.data['device_id']
        rows.sort(key=lambda row: (row['owner_id'] != own, row['created_at']))
        if any(not row['node'] for row in rows) and (self.allocation is None or self.allocation.done()):
            self.allocation = self.pool.submit(self.allocate, rows)
        for row in rows:
            if row['node'] and (row['id'] not in self.pending or self.pending[row['id']].done()):
                self.pending[row['id']] = self.pool.submit(self.sync, row['id'])
        self.pending = {key: value for key, value in self.pending.items() if not value.done()}

    def start(self):
        def run():
            while not self.stop_event.wait(1):
                try:
                    self.tick()
                except Exception:
                    LOG.exception('局域网任务同步失败')
        self.thread = threading.Thread(target=run, daemon=True, name='lan-task-scheduler')
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.pool.shutdown(wait=False, cancel_futures=True)
