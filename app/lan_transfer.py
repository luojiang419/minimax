"""远程下载确认协议：服务端签发文件收据，客户端落盘核验后才允许清理。"""
import hashlib
import re
import secrets
from pathlib import Path
from urllib.parse import unquote, quote

from fastapi import APIRouter, HTTPException, Request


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
