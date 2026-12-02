"""远程下载确认协议：服务端签发文件收据，客户端落盘核验后才允许清理。"""
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, quote

from fastapi import APIRouter, HTTPException, Request


class VideoRetention:
    def __init__(self, root, store, output_dir):
        self.store, self.output_dir = store, Path(output_dir)
        config = Path(root) / 'config'
        self.policy = config / 'video-retention.json'
        self.lock = Lock()
        if self.policy.is_file():
            self.hours = json.loads(self.policy.read_text(encoding='utf-8'))['hours']
        else:
            self.hours = 2 if (config / 'retain-transferred-videos').is_file() else None
        self.next_sweep = 0

    @property
    def enabled(self):
        return self.hours is not None

    def set_hours(self, hours):
        if type(hours) is not int or hours not in {0, 2, 4, 6, 12}:
            raise ValueError('自动清理时长须为 2、4、6、12 小时或不清理')
        from .browser_settings import write_json
        with self.lock:
            write_json(self.policy, {'hours': hours})
            self.hours = hours
            self.next_sweep = 0
        return {'hours': hours}

    def path(self, output):
        filename = unquote(output.removeprefix('/outputs/'))
        if output.startswith('/outputs/') and Path(filename).name == filename and filename.lower().endswith('.mp4') and '\\' not in filename:
            return self.output_dir / filename
        return None

    def schedule(self, task_ids, files, completed_at=None):
        if not self.enabled:
            return False
        paths = [(self.path(output), receipt) for output, receipt in files]
        if not paths or any(path is None for path, _ in paths):
            return False
        now = time.time()
        for path, receipt in paths:
            key = hashlib.sha256(f"{path.name}:{receipt['sha256']}".encode()).hexdigest()
            if not self.store.get('video-cleanup', key):
                finished = completed_at or (path.stat().st_mtime if path.is_file() else now)
                self.store.save('video-cleanup', key, {'key':key, 'name':path.name, 'sha256':receipt['sha256'],
                    'size':receipt['size'], 'finished_at':finished})
        for task_id in task_ids:
            if not self.store.get('retrieved-videos', task_id):
                self.store.save('retrieved-videos', task_id, {'id': task_id, 'received_at': now})
        return True

    def decorate(self, row):
        if self.enabled and self.store.get('retrieved-videos', row['id']):
            row['received_local'] = True
            row['output_available'] = bool(row.get('output') and (path := self.path(row['output'])) and path.is_file())
        return row

    def sweep(self, now=None):
        now = time.time() if now is None else now
        from .lan_storage import file_digest
        with self.lock:
            if not self.hours or now < self.next_sweep:
                return
            self.next_sweep = now + 60
            for row in self.store.rows('video-cleanup'):
                path = self.output_dir / row['name']
                if path.is_file():
                    stat = path.stat()
                    finished = row.get('finished_at', stat.st_mtime)
                    if finished + self.hours * 3600 > now:
                        continue
                    if stat.st_size == row['size'] and file_digest(path) == row['sha256']:
                        path.unlink(missing_ok=True)
                self.store.delete('video-cleanup', row['key'])


def install_transfer(app, runtime):
    router = APIRouter(prefix='/api/lan/transfer')

    def actor(request):
        owner = runtime.session(request)
        return owner['device_id'] if owner else hashlib.sha256(request.headers.get('authorization', '').encode()).hexdigest()

    def headers(request):
        return {'Authorization': request.headers['authorization']} if request.headers.get('authorization') else {}

    def validate(task):
        output = task.get('output', '')
        if not re.fullmatch(r'/outputs/[^/]+|/api/image-studio/images/[a-f0-9]{32}/file|/api/lan/works/[a-f0-9-]+/file', output):
            raise ValueError('作品传输路径无效')
        if unquote(output).split('/')[-1] in {'.', '..'} or '\\' in unquote(output):
            raise ValueError('作品传输路径无效')
        return output

    @router.post('/manifest')
    def manifest(task: dict, request: Request):
        output = validate(task)
        if request.headers.get('authorization') and runtime.image_studio is not None and hasattr(runtime.image_studio, 'keys'):
            principal = runtime.image_studio.keys.principal(request)
            if principal.role == 'api' and output.startswith('/api/lan/works/'):
                raise HTTPException(403, '图片 API Key 不访问局域网共享作品')
        receipt = {'receipt': secrets.token_urlsafe(32), **runtime.media_digest(output, headers(request)),
                   'output': output, 'id': task['id'], 'kind': task['kind'], 'actor': actor(request)}
        runtime.store.save('transfers', receipt['receipt'], receipt)
        return {key: receipt[key] for key in ('receipt', 'sha256', 'size')}

    @router.post('/confirm')
    def confirm(ack: dict, request: Request):
        receipt = runtime.store.get('transfers', ack['receipt'])
        if not receipt:
            raise HTTPException(404, '下载收据不存在')
        if receipt.get('actor') != actor(request):
            raise HTTPException(403, '下载确认必须由接收作品的客户端完成')
        if receipt.get('deleted'):
            return {'deleted': True}
        if receipt.get('retained'):
            return {'deleted': False, 'retained': True}
        if ack['sha256'] != receipt['sha256'] or ack['size'] != receipt['size']:
            raise HTTPException(409, '本地文件与远程作品不一致，未删除云端作品')
        actual = runtime.media_digest(receipt['output'], headers(request))
        if actual['size'] != receipt['size'] or actual['sha256'] != receipt['sha256']:
            raise HTTPException(409, '远程作品已变化，未删除')
        if receipt['kind'] in {'video', 'video-variant'} and runtime.retention.schedule(
                [receipt['id']], [(receipt['output'], actual)]):
            runtime.store.save('transfers', ack['receipt'], {'retained': True, 'actor': receipt['actor']})
            return {'deleted': False, 'retained': True}
        if receipt['output'].startswith('/api/lan/works/'):
            if runtime.config.data['server_enabled']:
                runtime.store.save('transfers', ack['receipt'], {'retained': True, 'actor': receipt['actor']})
                return {'deleted': False, 'retained': True}
            identifier = receipt['output'].split('/')[-2]
            work = runtime.store.get('works', identifier)
            runtime.cleanup_work_source(work)
            Path(work['local_path']).unlink()
            runtime.store.delete('works', identifier)
            if not any(item.get('job_id') == work['job_id'] for item in runtime.store.rows('works')):
                runtime.store.delete('tasks', work['job_id'])
        elif receipt['kind'] == 'image':
            runtime.local_request('/api/image-studio/images/' + receipt['id'], method='DELETE')
        elif receipt['kind'] == 'video-variant':
            runtime.local_request('/api/works/' + quote('file:' + unquote(receipt['output'].removeprefix('/outputs/')), safe=':'), method='DELETE', headers=headers(request))
        elif receipt['kind'] == 'clone':
            manager = runtime.clone_manager
            with manager._control:
                task = manager.get(receipt['id'])
                if task['status'] not in {'done', 'completed', 'succeeded'}:
                    raise HTTPException(409, '任务尚未完成')
                path = runtime.storage.output_dir / unquote(receipt['output'].removeprefix('/outputs/'))
                path.unlink()
                manager._discard_task_locked(receipt['id'])
        else:
            runtime.local_request('/api/works/' + receipt['id'], method='DELETE')
            if hasattr(runtime.jobs, 'forget_transferred'):
                runtime.jobs.forget_transferred(receipt['id'])
        runtime.store.save('transfers', ack['receipt'], {'deleted': True, 'actor': actor(request)})
        return {'deleted': True}

    app.include_router(router)
