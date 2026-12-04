"""工作台局域网协作入口：发现、服务器连接、空闲执行与作品共享。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import mimetypes
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from .lan_assistant import AssistantBalancer, AssistantBusy, BUSY_MESSAGE, busy_response, local_execution, uses_local_model
from .lan_config import LanConfig, LanDiscovery
from .lan_storage import CollaborationStore, LanStorage, file_digest
from .lan_tasks import ADAPTERS, FINAL, SUCCESS, LanTaskBroker

LOG = logging.getLogger(__name__)
ASSET_FIELDS = ('first_frame', 'last_frame', 'reference_images', 'reference_videos', 'reference_audios', 'control_video')


def url_path(path):
    """作品路径含中文文件名（如“本地H3-…”）；urllib 只接受 ASCII URL，按路径编码，已编码的不重复编码。"""
    return quote(unquote(path), safe='/')


class LanRuntime:
    def __init__(self, root, jobs, *, input_dir, output_dir, image_studio=None, clone_manager=None, busy_extra=lambda: False):
        self.root, self.jobs = Path(root), jobs
        self.image_studio, self.clone_manager = image_studio, clone_manager
        self.busy_extra = busy_extra
        self.config = LanConfig(self.root)
        self.worker_key = self.worker_keys().get('worker_key', '')
        self.store = CollaborationStore(self.root)
        self.storage = LanStorage(self, input_dir, output_dir)
        from .lan_transfer import VideoRetention
        self.retention = VideoRetention(self.root, self.store, self.storage.output_dir)
        self.execution_lock = threading.RLock()
        self.internal_key = secrets.token_urlsafe(32)
        self.assistant_active = 0
        self.assistants = AssistantBalancer(self)
        self.broker = LanTaskBroker(self)
        from .lan_direct import DirectTaskArchive
        self.direct = DirectTaskArchive(self)
        self.port = int(os.environ.get('MINIMAX_LAN_PORT', '47864'))
        self.local_url = ''
        self.listener_server = None
        self.listener_thread = None
        self.discovery = LanDiscovery(self.info, port=int(os.environ.get('MINIMAX_LAN_DISCOVERY_PORT', '47863')))
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def worker_keys(self):
        path = self.root / 'config/lan-worker-keys.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}

    def local_assistant_info(self):
        from .assistant_settings import load_assistant_settings
        from .prompt_optimizer import load_assistant_providers
        enabled = load_assistant_settings(self.root / 'config/assistant-settings.json')['enabled']
        providers = load_assistant_providers(self.root / 'config/assistant-providers.json') if enabled else []
        return {'enabled': bool(providers), 'providers': [
            {'id': provider['id'], 'name': provider['name'], 'model': provider['defaultModel']} for provider in providers]}

    def info(self):
        data = self.config.data
        import psutil
        address = next((item.address for values in psutil.net_if_addrs().values() for item in values
                        if item.family == socket.AF_INET and not item.address.startswith('127.')), '')
        return {**{key: data[key] for key in ('device_id', 'device_name', 'user_name', 'compute_enabled', 'server_enabled')},
                'address': address,
                'port': self.port, 'busy': self.busy(), 'assistant_available': self.local_assistant_info()['enabled'],
                'assistant_running': self.assistant_active, 'assistant_local': uses_local_model(self.root),
                'compute_enabled': bool(self.worker_key) or data['compute_enabled'] and not (data['server'] or self.config.cluster_only),
                'shared_directory': data['shared_directory'], 'cluster_only': self.config.cluster_only}

    def busy(self):
        return bool(self.assistant_active) or self.generation_busy()

    def generation_busy(self):
        if self.busy_extra():
            return True
        if self.jobs.list_active_jobs():
            return True
        if self.image_studio and any(row.get('status') not in FINAL for row in self.image_studio.list('jobs')):
            return True
        if self.clone_manager:
            with self.clone_manager.lock:
                if any(row.get('status') not in FINAL for row in self.clone_manager.tasks.values()):
                    return True
        return False

    def own_pending(self):
        return any(row['owner_id'] == self.config.data['device_id'] and row['status'] not in FINAL
                   for row in self.store.rows('tasks'))

    def configured_nodes(self):
        path = self.root / 'config/control-panel-settings.json'
        panel = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        nodes = [{'base_url': node['address'].rstrip('/'), 'device_name': node.get('name', node['address']), 'configured': True}
                 for node in panel.get('compute_nodes', []) if node.get('enabled', True)]
        cluster_path = self.root / 'config/cluster.json'
        if cluster_path.exists():
            cluster = json.loads(cluster_path.read_text(encoding='utf-8-sig'))
            if cluster.get('enabled'):
                for node in cluster.get('nodes', []):
                    if node['id'] != cluster['node_id'] and node.get('gpu') and node.get('enabled', True):
                        nodes.append({'base_url': node['public_url'].rstrip('/'),
                                      'device_name': node.get('name', node['id']), 'cluster_key': cluster['secret'], 'configured': True})
        keys = self.worker_keys().get('nodes', {})
        for node in nodes:
            if key := keys.get(node['base_url']):
                node['cluster_key'] = key
        return list({node['base_url']: node for node in nodes}.values())

    def connected_server(self):
        server = self.config.data['server']
        if server:
            peer = next((peer for peer in self.discovery.devices() if peer['device_id'] == server['device_id']), None)
            if peer and peer['base_url'] != server['base_url']:
                server = {**server, 'base_url': peer['base_url']}
                self.config.save({'server': server})
        return server

    def execution_nodes(self):
        own = {'base_url': '', 'device_name': self.config.data['device_name']}
        if self.config.data['server_enabled']:
            nodes = self.configured_nodes()
            return nodes if self.config.cluster_only else [*nodes, own]
        return [own, *(peer for peer in self.discovery.devices() if peer.get('compute_enabled'))]

    def upscale_execution_nodes(self, nodes):
        known = {node['base_url'] for node in nodes}
        return [*nodes, *({**node, 'archive_only': True} for node in self.configured_nodes()
                          if node['base_url'] not in known)]

    def node_info(self, node):
        if not node['base_url']:
            return {**self.info(), 'compute_enabled': not self.config.cluster_only}
        try:
            try:
                info = self.rpc(node, '/api/lan/info', method='GET', timeout=3)
            except HTTPException as exc:
                if exc.status_code != 404 or not node.get('configured'):
                    raise
                status = self.rpc(node, '/api/status', method='GET', timeout=3)
                queue = status.get('queue') or {}
                return {'compute_enabled': status.get('ready') is True,
                        'busy': bool(queue.get('running_count') or queue.get('queued_count')),
                        'generation_api': True}
            # 反向代理上的普通计算 API 可以独立使用，LAN 执行协议仍要求节点开放或持有集群密钥。
            if node.get('configured') and not info.get('cluster_only') and (urlsplit(node['base_url']).port or 80) != info['port']:
                if node.get('cluster_key'):
                    info['compute_enabled'] = True
                elif not info.get('compute_enabled'):
                    status = self.rpc(node, '/api/status', method='GET', timeout=3)
                    queue = status.get('queue') or {}
                    return {**info, 'compute_enabled': status.get('ready') is True,
                            'busy': bool(info.get('busy') or queue.get('running_count') or queue.get('queued_count')),
                            'generation_api': True}
            return info
        except (HTTPException, OSError, ValueError):
            return {'busy': True, 'compute_enabled': False, 'assistant_available': False}

    def request(self, base, path, payload=None, *, method='POST', headers=None, binary=False, timeout=180):
        body = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        req = urllib.request.Request(base.rstrip('/') + path, data=body, method=method,
                                     headers={'Content-Type': 'application/json', **(headers or {})})
        try:
            with self.opener.open(req, timeout=timeout) as response:
                return response.read() if binary else json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                detail = json.load(exc).get('detail', '节点请求失败')
            except ValueError:
                detail = '节点请求失败'
            raise HTTPException(exc.code, detail) from exc

    def rpc(self, node, path, payload=None, **options):
        if not node['base_url']:
            return self.request(self.local_url, path, payload, headers={'X-Minimax-Lan-Execute': self.internal_key}, **options)
        discovered = next((peer for peer in self.discovery.devices() if peer['device_id'] == node.get('device_id')), None)
        if discovered and not node.get('configured'):
            node = {**node, 'base_url': discovered['base_url']}
        headers = {}
        if node.get('token'):
            headers['X-Minimax-Lan-Session'] = node['token']
        if node.get('cluster_key'):
            headers['X-Minimax-Cluster-Key'] = node['cluster_key']
        return self.request(node['base_url'], path, payload, headers=headers, **options)

    def local_request(self, path, payload=None, **options):
        headers = {'X-Minimax-Lan-Execute': self.internal_key, **options.pop('headers', {})}
        return self.request(self.local_url, path, payload, headers=headers, **options)

    def download(self, node, path, destination):
        import os
        peer = next((peer for peer in self.discovery.devices() if peer['device_id'] == node.get('device_id')), None)
        if peer and not node.get('configured'):
            node = {**node, 'base_url': peer['base_url']}
        base = node['base_url'] or self.local_url
        headers = {'X-Minimax-Lan-Execute': self.internal_key} if not node['base_url'] else {}
        if node.get('cluster_key'):
            headers['X-Minimax-Cluster-Key'] = node['cluster_key']
        request = urllib.request.Request(base + path, headers=headers)
        with self.opener.open(request, timeout=180) as source, Path(destination).open('wb') as output:
            received = 0
            while chunk := source.read(1024 * 1024):
                output.write(chunk)
                received += len(chunk)
            expected = source.headers.get('Content-Length')
            if expected is not None and received != int(expected):
                raise ValueError('作品传输未完成，执行节点保留文件')
            output.flush()
            os.fsync(output.fileno())

    def cleanup_work_source(self, work):
        personal = work.get('local_copy_path')
        if personal and Path(personal).resolve() != Path(work['local_path']).resolve():
            Path(personal).unlink(missing_ok=True)
        personal = work.get('local_copy_path')
        if personal and Path(personal).resolve() != Path(work['local_path']).resolve():
            Path(personal).unlink(missing_ok=True)
        if work.get('source_node'):
            return
        if work.get('isUpscaleVariant'):
            try:
                self.local_request('/api/works/' + quote('file:' + work['source_filename'], safe=':'), method='DELETE')
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
            return
        if work['media_type'] == 'image' and work.get('source_image_id'):
            self.local_request('/api/image-studio/images/' + work['source_image_id'], method='DELETE')
        elif work.get('source_job_id'):
            try:
                self.local_request('/api/works/' + quote(work['source_job_id'], safe=':'), method='DELETE')
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
            if work.get('source_filename') and Path(work['source_filename']).name == work['source_filename']:
                (self.storage.output_dir / work['source_filename']).unlink(missing_ok=True)
            if hasattr(self.jobs, 'forget_transferred'):
                self.jobs.forget_transferred(work['source_job_id'])
            if work.get('task_kind') == 'clone' and self.clone_manager:
                with self.clone_manager._control:
                    if work['source_job_id'] in self.clone_manager.tasks:
                        self.clone_manager._discard_task_locked(work['source_job_id'])

    def media_digest(self, path, headers=None):
        request = urllib.request.Request(self.local_url + url_path(path),
            headers={'X-Minimax-Lan-Execute': self.internal_key, **(headers or {})})
        digest, size = hashlib.sha256(), 0
        with self.opener.open(request, timeout=180) as source:
            while chunk := source.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
            length = source.headers.get('Content-Length')
            if length is not None and size != int(length):
                raise ValueError('作品读取不完整，尚未删除源文件')
        return {'sha256': digest.hexdigest(), 'size': size}

    def original_collection(self, path, query):
        query = dict(query)
        limit = 100 if path == '/api/job-history' else 200
        query.update(offset=0, limit=limit, refresh='false')
        data = self.local_request(path + '?' + urlencode(query), method='GET')
        items = list(data['items'])
        while data.get('has_more'):
            query['offset'] += limit
            data = self.local_request(path + '?' + urlencode(query), method='GET')
            items.extend(data['items'])
        return {**data, 'items': items}

    def pack(self, payload, kind):
        result = dict(payload)
        if kind == 'video':
            def asset(value):
                if not value or isinstance(value, dict) or str(value).startswith('data:'):
                    return value
                relative = unquote(str(value)).removeprefix('/api/reference-input/')
                source = (self.storage.input_dir / relative).resolve()
                if not source.is_relative_to(self.storage.input_dir.resolve()):
                    raise ValueError('参考素材不在本机输入目录')
                return {'filename': source.name, 'data': base64.b64encode(source.read_bytes()).decode()}
            for field in ASSET_FIELDS:
                if field in result:
                    result[field] = [asset(value) for value in result[field]] if isinstance(result[field], list) else asset(result[field])
        elif kind.startswith('image'):
            def image(value):
                if isinstance(value, str) and (value.startswith('/') or '/api/reference-input/h3_refs/lan/' in value):
                    content = self.local_request(urlsplit(value).path, method='GET', binary=True)
                    mime = mimetypes.guess_type(urlsplit(value).path)[0] or 'image/png'
                    return 'data:' + mime + ';base64,' + base64.b64encode(content).decode()
                return value
            if 'image' in result:
                result['image'] = [image(value) for value in result['image']] if isinstance(result['image'], list) else image(result['image'])
            if result.get('mask'):
                result['mask'] = image(result['mask'])
            if kind == 'image-edit':
                identifier = result['source_image_id']
                work = self.store.get('works', identifier)
                if work:
                    descriptor, content = work, Path(work['local_path']).read_bytes()
                else:
                    descriptor = self.local_request('/api/image-studio/images/' + identifier, method='GET')
                    content = self.local_request(f'/api/image-studio/images/{identifier}/file', method='GET', binary=True)
                result['_lan_source_image'] = {'image': descriptor, 'data': base64.b64encode(content).decode()}
        elif kind == 'clone':
            identifiers = set()
            def visit(value):
                if isinstance(value, dict):
                    for item in value.values():
                        visit(item)
                elif isinstance(value, list):
                    for item in value:
                        visit(item)
                elif isinstance(value, str) and re.fullmatch('[a-f0-9]{32}', value):
                    identifiers.add(value)
            visit(result)
            assets = []
            for identifier in identifiers:
                folder = self.clone_manager.folder(identifier)
                if (folder / 'asset.json').is_file():
                    asset = self.clone_manager.asset(identifier)
                    assets.append({'metadata': asset, 'data': base64.b64encode((folder / asset['file']).read_bytes()).decode()})
            result['_lan_clone_assets'] = assets
        elif kind == 'upscale':
            _, source = self.upscale_source(result)
            result['_lan_upscale_source'] = base64.b64encode(source.read_bytes()).decode()
        return result

    def upscale_source(self, payload):
        if digest := payload.get('material_sha256'):
            material = self.storage.material(digest)
            if not material:
                raise HTTPException(404, '已上传的超分原片不存在')
            source = Path(material['path'])
            if source.suffix.lower() != '.mp4':
                raise HTTPException(400, '仅支持超分 MP4 原片')
            return None, source
        identifier = payload.get('work_id')
        filename = payload.get('filename')
        if identifier:
            work = self.store.get('works', identifier)
            if not work:
                raise HTTPException(404, '超分原片不存在')
        else:
            if not isinstance(filename, str) or Path(filename).name != filename or not filename.lower().endswith('.mp4'):
                raise HTTPException(400, '超分原片文件名无效')
            work = next((item for item in self.store.rows('works') if item['filename'] == filename), None)
        if work:
            local = self.storage.output_dir / work['filename']
            if local.is_file() and local.stat().st_size == work.get('size') and file_digest(local) == work.get('sha256'):
                source = local
            else:
                source = Path(work['local_path'])
        else:
            source = self.storage.output_dir / filename
        if work and (work['media_type'] != 'video' or work.get('isUpscaleVariant')) or source.suffix.lower() != '.mp4':
            raise HTTPException(400, '仅支持超分 MP4 原片')
        if not source.is_file():
            raise HTTPException(404, '超分原片不存在')
        return work, source

    def archive_inputs(self, payload, kind):
        payload = dict(payload)
        def archive(value):
            if isinstance(value, dict) and value.get('data'):
                content = base64.b64decode(value['data'].split(',')[-1])
                filename = value.get('filename', 'reference.png')
            elif isinstance(value, str) and value.startswith('data:'):
                mime, encoded = value.split(';base64,', 1)
                content = base64.b64decode(encoded)
                filename = 'reference' + (mimetypes.guess_extension(mime.removeprefix('data:')) or '.png')
            else:
                return value
            return self.storage.upload(content, filename, hashlib.sha256(content).hexdigest())['relative']
        if kind == 'video':
            for field in ASSET_FIELDS:
                if field in payload:
                    value = payload[field]
                    payload[field] = [archive(item) for item in value] if isinstance(value, list) else archive(value)
        elif kind == 'image' and payload.get('image'):
            values = payload['image'] if isinstance(payload['image'], list) else [payload['image']]
            payload['image'] = ['/api/reference-input/' + archive(value) if isinstance(value, str) and value.startswith('data:') else value for value in values]
        return payload

    def unpack(self, payload, kind):
        payload = dict(payload)
        if kind == 'clone':
            for asset in payload.pop('_lan_clone_assets', []):
                metadata = asset['metadata']
                if metadata['file'] not in {'image.png', 'source.mp4'}:
                    raise ValueError('克隆素材文件名不正确')
                folder = self.clone_manager.folder(metadata['id'])
                folder.mkdir(parents=True, exist_ok=True)
                (folder / metadata['file']).write_bytes(base64.b64decode(asset['data']))
                (folder / 'asset.json').write_text(json.dumps(metadata, ensure_ascii=False), encoding='utf-8')
        if kind == 'image-edit':
            source = payload.pop('_lan_source_image')
            image = dict(source['image'])
            identifier = hashlib.sha256(base64.b64decode(source['data'])).hexdigest()[:32]
            image.update(id=identifier, url=f'/api/image-studio/images/{identifier}/file')
            self.image_studio.directory.mkdir(parents=True, exist_ok=True)
            (self.image_studio.directory / (identifier + '.png')).write_bytes(base64.b64decode(source['data']))
            self.image_studio.save('images', image)
            payload['source_image_id'] = identifier
        if kind == 'upscale':
            content = base64.b64decode(payload.pop('_lan_upscale_source'))
            fingerprint = hashlib.sha256(payload['request_id'].encode() + content).hexdigest()
            filename = f'lan-upscale-input-{fingerprint}.mp4'
            self.storage.output_dir.mkdir(parents=True, exist_ok=True)
            (self.storage.output_dir / filename).write_bytes(content)
            payload['filename'] = filename
        return payload

    def resolve_assistant_materials(self, request):
        request = dict(request)
        request['images'] = list(request.get('images', []))
        request['videoFrames'] = list(request.get('videoFrames', []))
        for material in request.pop('lanMaterials', []):
            saved = self.storage.material(material['sha256'])
            if not saved:
                raise ValueError('服务器参考素材不存在，请重新添加')
            if material['kind'] == 'Picture':
                from PIL import Image, ImageOps
                from io import BytesIO
                with Image.open(saved['path']) as source:
                    image = ImageOps.exif_transpose(source).convert('RGB')
                    image.thumbnail((2048, 2048))
                    buffer = BytesIO()
                    image.save(buffer, format='JPEG', quality=85)
                request['images'].append({'tag': material['tag'], 'name': saved['filename'],
                    'dataUrl': 'data:image/jpeg;base64,' + base64.b64encode(buffer.getvalue()).decode()})
            elif material['kind'] == 'Video':
                from .thumbnails import video_thumbnail
                frame = video_thumbnail(Path(saved['path']), self.root / 'outputs/lan-thumbnails').read_bytes()
                request['videoFrames'].append({'tag': material['tag'], 'name': saved['filename'], 'timeSeconds': 0,
                    'dataUrl': 'data:image/jpeg;base64,' + base64.b64encode(frame).decode()})
        return request

    def owner(self):
        return {key: self.config.data[key] for key in ('device_id', 'device_name', 'user_name')}

    def session(self, request):
        token = request.headers.get('x-minimax-lan-session', '')
        return self.store.get('sessions', hashlib.sha256(token.encode()).hexdigest()) if token else None

    def guard_worker(self, request):
        if hmac.compare_digest(request.headers.get('x-minimax-lan-execute', ''), self.internal_key):
            return
        if self.worker_key:
            if hmac.compare_digest(request.headers.get('x-minimax-cluster-key', ''), self.worker_key):
                return
            raise HTTPException(403, '集群算力节点访问密钥无效')
        cluster_path = self.root / 'config/cluster.json'
        if cluster_path.exists():
            cluster = json.loads(cluster_path.read_text(encoding='utf-8-sig'))
            if cluster.get('enabled') and hmac.compare_digest(request.headers.get('x-minimax-cluster-key', ''), cluster['secret']):
                return
        if (request.scope.get('server') or ('', self.port))[1] != self.port:
            # 已配置的云端节点沿用其计算 API 的访问策略；不将 LAN 共享开关强加到原接口。
            if self.image_studio is not None and hasattr(self.image_studio, 'keys'):
                self.image_studio.keys.principal(request)
            return
        address = ipaddress.ip_address(request.client.host)
        if self.config.data['server'] or not self.config.data['compute_enabled'] or not address.is_private:
            raise HTTPException(403, '本机未向局域网共享算力')

    def start_listener(self, app):
        if self.listener_server:
            return
        import uvicorn
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(('0.0.0.0', self.port))
        listener.listen(128)
        self.port = listener.getsockname()[1]
        self.local_url = f'http://127.0.0.1:{self.port}'
        self.listener_server = uvicorn.Server(uvicorn.Config(app, log_level='warning', lifespan='off'))
        self.listener_thread = threading.Thread(target=self.listener_server.run, kwargs={'sockets': [listener]},
                                                daemon=True, name='lan-api')
        self.listener_thread.start()

    def start(self, app):
        if self.worker_key:
            if self.retention.enabled:
                self.broker.start()
            return
        if self.config.data['compute_enabled'] or self.config.data['server_enabled']:
            self.start_listener(app)
        self.discovery.start()
        self.broker.start()

    def stop(self):
        self.discovery.stop()
        self.broker.stop()
        if self.listener_server:
            self.listener_server.should_exit = True
            self.listener_thread.join(timeout=3)


def install_lan(app, jobs, *, root, input_dir, output_dir, image_studio=None, clone_manager=None, busy_extra=lambda: False):
    runtime = LanRuntime(root, jobs, input_dir=input_dir, output_dir=output_dir,
                         image_studio=image_studio, clone_manager=clone_manager, busy_extra=busy_extra)
    app.state.lan = runtime
    from .lan_assistant import bind
    bind(runtime)
    router = APIRouter(prefix='/api/lan')

    def local(request):
        from .qwen_keys import check_management_request
        check_management_request(request)

    def assistant_owner(request):
        if runtime.session(request) is None:
            local(request)

    @router.get('/info')
    def info():
        return runtime.info()

    @router.get('/local/upscale-executions')
    def local_upscale_executions(request: Request):
        local(request)
        items = []
        for worker in runtime.store.rows('workers'):
            if worker['kind'] != 'upscale' or worker.get('canceled_before_submit'):
                continue
            if worker.get('confirmed') and not worker.get('awaiting_requester'):
                continue
            task = runtime.store.get('tasks', worker['id'])
            if task and task['status'] == 'done' and (task.get('received_local') or not task['payload'].get('request_local_copy') and not task['payload'].get('return_to_client')):
                continue
            record = worker['record']
            if record['status'] in {'queued', 'running'}:
                try:
                    record = runtime.local_request('/api/upscale/' + worker['raw_id'], method='GET', timeout=3)
                except HTTPException as exc:
                    if exc.status_code != 404:
                        raise
                    record = {'status':'failed', 'error':'执行服务已中断'}
            expires = None
            status = record['status']
            if status == 'done':
                expires = (worker.get('handoff_at') or record.get('completed_at') or worker.get('created_at', 0)) + 600
                if expires <= time.time():
                    continue
                status = 'returning' if worker.get('confirmed') or task and task['status'] == 'done' else 'staging'
            items.append({'id': worker['id'], 'kind': 'upscale-execution',
                          'status': status, 'expires_at': expires,
                          'filename': worker.get('filename'), 'created_at': worker.get('created_at', 0),
                          'started_at': record.get('started_at'), 'error': record.get('error')})
        for delivery in runtime.store.rows('upscale-deliveries'):
            if delivery.get('received_local'):
                continue
            if delivery['status'] == 'queued':
                delivery = runtime.local_request('/api/upscale/' + delivery['id'], method='GET')
            expires = None
            if delivery['status'] == 'done':
                expires = (delivery.get('completed_at') or delivery['created_at']) + 600
                if expires <= time.time():
                    continue
            items.append({key: delivery.get(key) for key in ('id', 'kind', 'filename', 'created_at', 'error')}
                         | {'status': 'returning' if delivery['status'] == 'done' else delivery['status'], 'expires_at': expires})
        return {'items': items}

    @router.get('/local/state')
    def state(request: Request):
        local(request)
        server = runtime.connected_server()
        server_error = ''
        if server:
            try:
                assistant = runtime.rpc(server, '/api/lan/assistant/info', method='GET', timeout=5)
            except (HTTPException, OSError, ValueError) as error:
                assistant = {'enabled': False, 'offline': True}
                server_error = str(error.detail if isinstance(error, HTTPException) else error)
        else:
            assistant = assistant_info(request)
        return {**runtime.config.data, 'server': {key: value for key, value in server.items() if key != 'token'} if server else None,
                'devices': runtime.discovery.devices(), 'self': runtime.info(), 'assistant': assistant,
                'discovery_error': runtime.discovery.error, 'server_error': server_error,
                'effective_works_directory': str(runtime.storage.directory())}

    @router.post('/local/settings')
    def save_settings(payload: dict, request: Request):
        local(request)
        allowed = {key: value for key, value in payload.items()
                   if key in {'device_name', 'user_name', 'access_code', 'compute_enabled', 'server_enabled', 'cluster_only'}}
        if runtime.config.data['server'] and any(key in allowed for key in ('device_name', 'user_name')):
            runtime.rpc(runtime.config.data['server'], '/api/lan/session/identity',
                        {**runtime.owner(), **{key: allowed[key] for key in ('device_name', 'user_name') if key in allowed}})
        with runtime.execution_lock:
            runtime.config.save(allowed)
        if runtime.config.data['compute_enabled'] or runtime.config.data['server_enabled']:
            runtime.start_listener(app)
        return state(request)

    @router.post('/session')
    def session(payload: dict):
        if not runtime.config.data['server_enabled'] or not hmac.compare_digest(str(payload.get('access_code', '')), runtime.config.data['access_code']):
            raise HTTPException(401, '服务器未开启或访问码不正确')
        owner = {key: payload[key] for key in ('device_id', 'device_name', 'user_name')}
        token = secrets.token_urlsafe(32)
        runtime.store.save('sessions', hashlib.sha256(token.encode()).hexdigest(), owner)
        return {'token': token, **runtime.info()}

    @router.post('/local/connect')
    def connect(payload: dict, request: Request):
        local(request)
        if runtime.config.data['server_enabled']:
            raise HTTPException(409, '请先关闭本机服务器')
        if runtime.busy() or runtime.own_pending():
            raise HTTPException(409, '请先完成或取消本机任务，再连接服务器')
        from .cluster_management import public_address
        base = public_address(payload['base_url'])
        result = runtime.request(base, '/api/lan/session', {**runtime.owner(), 'access_code': payload['access_code']})
        if result['device_id'] == runtime.config.data['device_id']:
            raise ValueError('不能连接自己的服务器')
        runtime.config.save({'server': {**result, 'base_url': base}})
        return state(request)

    @router.post('/session/identity')
    def update_identity(payload: dict, request: Request):
        owner = runtime.session(request)
        if owner is None or payload.get('device_id') != owner['device_id']:
            raise HTTPException(401, '设备连接身份不正确')
        runtime.store.save('sessions', hashlib.sha256(request.headers['x-minimax-lan-session'].encode()).hexdigest(),
                           {key: payload[key] for key in ('device_id', 'device_name', 'user_name')})
        return {'updated': True}

    @router.post('/local/disconnect')
    def disconnect(request: Request):
        local(request)
        runtime.config.save({'server': None})
        return state(request)

    @router.get('/assistant/info')
    def assistant_info(request: Request):
        assistant_owner(request)
        info = runtime.local_assistant_info()
        from .assistant_settings import load_assistant_settings
        enabled = load_assistant_settings(runtime.root / 'config/assistant-settings.json')['enabled']
        if runtime.config.cluster_only:
            info['providers'] = []
            info['enabled'] = enabled and bool(runtime.assistants.candidates())
        info['optimization_enabled'] = enabled and (info['enabled'] or not runtime.config.cluster_only and
            runtime.config.data['server_enabled'] and bool(runtime.configured_nodes()))
        if runtime.config.data['server_enabled']:
            info['enabled'] = info['optimization_enabled']
        return info

    @router.get('/upscale/availability')
    async def upscale_availability(idle_only: bool = False):
        nodes = [node for node in runtime.execution_nodes() if node['base_url']]
        if idle_only:
            nodes = runtime.upscale_execution_nodes(nodes)
            reserved = {row['node']['base_url'] for row in runtime.store.rows('tasks')
                        if row.get('node') and row['status'] not in FINAL}
            nodes = [node for node in nodes if node['base_url'] not in reserved]
        infos = await asyncio.gather(*(asyncio.to_thread(runtime.node_info, node) for node in nodes))
        available = any(info.get('compute_enabled') and not info.get('generation_api')
                        and info.get('device_id') != runtime.config.data['device_id']
                        and (not idle_only or not info.get('busy')) for info in infos)
        return {'remote_available': available, **({'idle_only': True} if idle_only else {})}

    @router.post('/upscale/local-archive')
    def upscale_local_archive(payload: dict, request: Request):
        owner = runtime.session(request) or runtime.owner()
        return runtime.broker.create('upscale', {**payload, 'return_to_client': True}, owner)

    def acknowledge_upscale(task):
        if task.get('received_local'):
            return
        task['delivery_notice_pending'] = bool(task['node']['base_url'])
        task['received_local'] = True
        runtime.store.save('tasks', task['id'], task)

    @router.delete('/upscale/received/{identifier}')
    def shared_upscale_received(identifier: str, request: Request):
        task = runtime.store.get('tasks', identifier)
        owner = runtime.session(request) or runtime.owner()
        if not task or task['kind'] != 'upscale' or task['owner_id'] != owner['device_id'] or not task['payload'].get('request_local_copy'):
            raise HTTPException(404, '超分任务不存在')
        if task['status'] != 'done':
            raise HTTPException(409, '超分尚未完成')
        acknowledge_upscale(task)
        return {'received': True}

    @router.get('/upscale/results/{filename}')
    @router.delete('/upscale/results/{filename}')
    def private_upscale_result(filename: str, request: Request):
        identifier = filename.removesuffix('.mp4')
        task = runtime.store.get('tasks', identifier)
        owner = runtime.session(request) or runtime.owner()
        if not task or task['owner_id'] != owner['device_id'] or task['kind'] != 'upscale' or not task['payload'].get('return_to_client'):
            raise HTTPException(404, '超分成片不存在')
        path = runtime.broker.private_upscale_path(identifier)
        if task['status'] != 'done':
            raise HTTPException(404, '超分成片不存在')
        if request.method == 'DELETE':
            acknowledge_upscale(task)
            path.unlink(missing_ok=True)
            return {'deleted': True}
        if not path.is_file():
            raise HTTPException(404, '超分成片不存在')
        return FileResponse(path, filename=task['name'], media_type='video/mp4')

    @router.get('/queue')
    def queue(request: Request):
        owner = runtime.session(request) or runtime.owner()
        tasks = [row for row in runtime.broker.rows() if not row.get('return_to_client') or row['owner_id'] == owner['device_id']]
        return {'items': sorted([*tasks, *runtime.direct.rows()], key=lambda item: item['created_at'])}

    @router.post('/assistant/optimize')
    def optimize(payload: dict, request: Request):
        assistant_owner(request)
        try:
            return runtime.assistants.optimize(payload)
        except AssistantBusy as exc:
            return busy_response(exc)

    @router.post('/assistant/chat')
    def chat(payload: dict, request: Request):
        assistant_owner(request)
        return runtime.assistants.chat(payload)

    @router.post('/worker/optimize')
    def worker_optimize(payload: dict, request: Request):
        runtime.guard_worker(request)
        from .prompt_optimizer import optimize_preferred_prompt
        with runtime.execution_lock:
            # 本地模型与生成共用本机 GPU：正在生成时拒绝（未执行），服务器改派或稍后重试。
            if uses_local_model(runtime.root) and runtime.generation_busy():
                return busy_response(AssistantBusy(BUSY_MESSAGE))
            runtime.assistant_active += 1
        try:
            with local_execution():
                return optimize_preferred_prompt({key: value for key, value in payload.items()
                                                  if key not in {'providerId', 'apiKey', 'baseUrl', 'model', 'apiType'}})
        finally:
            with runtime.execution_lock:
                runtime.assistant_active -= 1

    @router.post('/worker/submit')
    def worker_submit(payload: dict, request: Request):
        runtime.guard_worker(request)
        return runtime.broker.worker_submit(payload)

    @router.post('/worker/optimize-image')
    def worker_optimize_image(payload: dict, request: Request):
        runtime.guard_worker(request)
        from .image_prompt_optimizer import optimize_image_prompt
        options = dict(payload['options'])
        if options.get('mask'):
            options['mask'] = base64.b64decode(options['mask'])
        with runtime.execution_lock:
            runtime.assistant_active += 1
        try:
            with local_execution():
                return optimize_image_prompt(payload['prompt'], [base64.b64decode(value) for value in payload['references']], **options)
        finally:
            with runtime.execution_lock:
                runtime.assistant_active -= 1

    @router.get('/worker/task/{identifier}')
    def worker_status(identifier: str, request: Request):
        runtime.guard_worker(request)
        return runtime.broker.worker_status(identifier)

    @router.post('/worker/cancel/{identifier}')
    def worker_cancel(identifier: str, payload: dict, request: Request):
        runtime.guard_worker(request)
        with runtime.execution_lock:
            row = runtime.store.get('workers', identifier)
            if row is None:
                row = {'id': identifier, 'kind': payload['kind'], 'owner_id': payload['owner_id'],
                       'canceled_before_submit': True, 'record': {'status': 'canceled', 'message': '接收前已取消'}}
            elif row['kind'] == 'upscale':
                row = runtime.broker.worker_status(identifier, resume_upscale=False)
                if row['record']['status'] in FINAL and row['record']['status'] != 'canceled':
                    directory = runtime.storage.output_dir
                    source = directory / row['temporary_source']
                    for result in directory.glob(source.stem + '-*.mp4'):
                        result.unlink(missing_ok=True)
                    source.unlink(missing_ok=True)
                    row['confirmed'] = True
                    row['media_paths'] = []
                    row['record'] = {'status': 'canceled', 'message': '超分已取消'}
            elif row['record']['status'] not in FINAL:
                row['record'] = runtime.local_request(ADAPTERS[row['kind']][1] + row['raw_id'], method='DELETE')
            runtime.store.save('workers', identifier, row)
            return row

    @router.get('/worker/media/{identifier}/{index}')
    def worker_media(identifier: str, index: int, request: Request):
        runtime.guard_worker(request)
        row = runtime.broker.worker_status(identifier)
        if not row or row['record']['status'] not in SUCCESS and not (row['kind'].startswith('image') and row['record']['status'] in FINAL and row['record'].get('images')):
            raise HTTPException(409, '作品尚未生成完成')
        path = runtime.broker.media_paths(row)[index]
        response = runtime.opener.open(urllib.request.Request(runtime.local_url + url_path(path),
            headers={'X-Minimax-Lan-Execute': runtime.internal_key}), timeout=180)
        def chunks():
            with response:
                while chunk := response.read(1024 * 1024):
                    yield chunk
        length = response.headers.get('Content-Length')
        return StreamingResponse(chunks(), media_type='application/octet-stream', headers={'Content-Length': length} if length else {})

    @router.post('/worker/confirm/{identifier}')
    def confirm(identifier: str, payload: dict, request: Request):
        runtime.guard_worker(request)
        row = runtime.broker.worker_status(identifier)
        if row.get('confirmed'):
            if payload.get('requester_received') and row.get('awaiting_requester'):
                row['awaiting_requester'] = False
                runtime.store.save('workers', identifier, row)
            return {'retained': True} if row.get('retained') else {'deleted': True}
        paths = runtime.broker.media_paths(row)
        if len(paths) != len(payload['files']):
            raise HTTPException(409, '作品数量与接收确认不一致，未删除')
        for path, receipt in zip(paths, payload['files']):
            actual = runtime.media_digest(path)
            if actual['size'] != receipt['size'] or actual['sha256'] != receipt['sha256']:
                raise HTTPException(409, '作品接收校验不一致，执行节点保留文件')
        row['handoff_at'] = time.time()
        row['awaiting_requester'] = row['kind'] == 'upscale' and bool(payload.get('awaiting_requester'))
        if row['kind'] in {'video', 'upscale'} and not row.get('return_to_client') and runtime.retention.schedule(
                [identifier, row['raw_id']], list(zip(paths, payload['files'])), row['record'].get('completed_at')):
            if row['kind'] == 'upscale':
                (runtime.storage.output_dir / row['temporary_source']).unlink(missing_ok=True)
            row.update(confirmed=True, retained=True, media_paths=paths)
            runtime.store.save('workers', identifier, row)
            return {'retained': True}
        if row['kind'].startswith('image'):
            for image in row['record']['images']:
                runtime.local_request('/api/image-studio/images/' + image['id'], method='DELETE')
        elif row['kind'] == 'video':
            runtime.local_request('/api/works/' + row['raw_id'], method='DELETE')
        elif row['kind'] == 'upscale':
            runtime.local_request('/api/works/' + quote('file:' + unquote(paths[0].removeprefix('/outputs/')), safe=':'), method='DELETE')
            (runtime.storage.output_dir / row['temporary_source']).unlink(missing_ok=True)
        else:
            from .cluster import delete_worker_work
            output = row['record'].get('result', {}).get('video', '')
            if output.startswith('/outputs/'):
                (runtime.storage.output_dir / unquote(output.removeprefix('/outputs/'))).unlink(missing_ok=True)
        for path in paths[1:] if not row['kind'].startswith('image') else []:
            if path.startswith('/outputs/'):
                runtime.local_request('/api/works/' + quote('file:' + unquote(path.removeprefix('/outputs/')), safe=':'), method='DELETE')
        if row['kind'] == 'video' and hasattr(runtime.jobs, 'forget_transferred'):
            runtime.jobs.forget_transferred(row['raw_id'])
        row['confirmed'] = True
        row['media_paths'] = paths
        row['record'] = {'status': row['record']['status']}
        runtime.store.save('workers', identifier, row)
        return {'deleted': True}

    @router.get('/local/storage')
    def storage_settings(request: Request):
        local(request)
        return {key: runtime.config.data[key] for key in ('works_directory', 'shared_directory')}

    @router.post('/local/storage')
    def save_storage(payload: dict, request: Request):
        local(request)
        return runtime.storage.set_paths(payload.get('works_directory', ''), payload.get('shared_directory', ''))

    @router.get('/local/cache')
    def cache_info(request: Request):
        local(request)
        return runtime.storage.cache_info()

    @router.get('/local/works')
    def local_works(request: Request):
        local(request)
        all_items = runtime.store.rows('works')
        items = [item for item in all_items if item['owner_id'] == runtime.config.data['device_id']]
        excluded = {item['filename'] for item in all_items if item['owner_id'] != runtime.config.data['device_id']}
        excluded.update(item['source_filename'] for item in all_items if not item.get('source_node') and item.get('source_filename'))
        excluded.update(row['temporary_source'] for row in runtime.store.rows('workers') if row.get('temporary_source'))
        media = request.query_params.get('media_type', 'all')
        if media == 'upscaled':
            items = [item for item in items if item.get('isUpscaleVariant')]
        elif media != 'all':
            items = [item for item in items if item['media_type'] == media]
        query = request.query_params.get('query', '').casefold()
        items = [item for item in items if not query or query in json.dumps(item, ensure_ascii=False).casefold()]
        return {'items': [{**item, 'clientLocal': True, 'clientLocalPath': item['local_path'],
                          'output': '/api/lan/local/media?path=' + quote(item['output'], safe='')} for item in items],
                'excluded_filenames': list(excluded)}

    @router.get('/local/media')
    def local_media(path: str, request: Request):
        local(request)
        match = re.fullmatch('/api/lan/works/([a-f0-9-]+)/(file|thumbnail)', path)
        if not match:
            raise HTTPException(400, '本机作品路径无效')
        work = runtime.store.get('works', match[1])
        if not work:
            raise HTTPException(404, '本机作品不存在')
        if match[2] == 'thumbnail' and work['media_type'] == 'video':
            from .thumbnails import video_thumbnail
            return FileResponse(video_thumbnail(Path(work['local_path']), runtime.root / 'outputs/lan-thumbnails'))
        return FileResponse(work['local_path'])

    @router.delete('/local/cache')
    def clear_cache(request: Request):
        local(request)
        return runtime.storage.clear_cache()

    @router.get('/materials/{digest}')
    def material(digest: str):
        item = runtime.storage.material(digest)
        if not item:
            raise HTTPException(404, '服务器没有这份素材')
        return runtime.storage.public_material(item)

    @router.post('/materials/{digest}/clone')
    def clone_material(digest: str):
        previous = runtime.store.get('clone-materials', digest)
        if previous:
            return previous
        material = runtime.storage.material(digest)
        if not material:
            raise HTTPException(404, '参考素材不存在')
        kind = 'video' if material['mime'].startswith('video/') else 'image'
        identifier = digest[:32]
        folder = runtime.clone_manager.folder(identifier)
        folder.mkdir(parents=True, exist_ok=True)
        filename = 'source.mp4' if kind == 'video' else 'image.png'
        path = folder / filename
        extra = {}
        if kind == 'video':
            import shutil
            from .clone_center import probe
            shutil.copyfile(material['path'], path)
            extra = probe(path)
        else:
            from PIL import Image, ImageOps
            with Image.open(material['path']) as source:
                ImageOps.exif_transpose(source).convert('RGB').save(path, format='PNG')
        asset = {'id': identifier, 'file': filename, 'name': material['filename'], 'kind': kind,
                 'url': f'/api/clone/assets/{identifier}/media', **extra}
        (folder / 'asset.json').write_text(json.dumps(asset, ensure_ascii=False), encoding='utf-8')
        return runtime.store.save('clone-materials', digest, asset)

    @router.put('/materials/{digest}')
    async def upload(digest: str, request: Request, filename: str):
        content = await request.body()
        item = await asyncio.to_thread(runtime.storage.upload, content, filename, digest)
        return runtime.storage.public_material(item)

    @router.get('/materials/{digest}/thumbnail')
    def material_thumbnail(digest: str):
        material = runtime.storage.material(digest)
        if not material:
            raise HTTPException(404, '参考素材不存在')
        if material['mime'].startswith('video/'):
            from .thumbnails import video_thumbnail
            return FileResponse(video_thumbnail(Path(material['path']), runtime.root / 'outputs/lan-thumbnails'))
        from PIL import Image, ImageOps
        from io import BytesIO
        with Image.open(material['path']) as source:
            image = ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail((640, 640))
            buffer = BytesIO()
            image.save(buffer, format='JPEG', quality=82)
        return Response(buffer.getvalue(), media_type='image/jpeg')

    @router.get('/works/{identifier}/file')
    def work_file(identifier: str):
        work = runtime.store.get('works', identifier)
        if not work:
            raise HTTPException(404, '作品不存在')
        path = runtime.storage.work_file(work)
        if path is None:
            raise HTTPException(410, '作品文件已不存在')
        return FileResponse(path, filename=work['filename'])

    @router.get('/works/{identifier}/path')
    def work_path(identifier: str, request: Request):
        work = runtime.store.get('works', identifier)
        if not work:
            raise HTTPException(404, '作品不存在')
        # 连接客户端只拿共享路径，绝不把服务器盘符作为自己的路径打开。
        archive = runtime.storage.work_file(work)
        if archive is None:
            raise HTTPException(410, '作品文件已不存在')
        if runtime.session(request):
            path = work['shared_path']
        else:
            personal = work.get('local_copy_path')
            path = personal if personal and Path(personal).is_file() else str(archive)
        if not path:
            raise HTTPException(409, '服务器尚未配置其他设备可访问的共享路径，请下载作品')
        return {'path': path}

    @router.get('/works/{identifier}/thumbnail')
    def work_thumbnail(identifier: str):
        work = runtime.store.get('works', identifier)
        if not work:
            raise HTTPException(404, '作品不存在')
        path = runtime.storage.work_file(work)
        if path is None:
            raise HTTPException(410, '作品文件已不存在')
        if work['media_type'] == 'image':
            return FileResponse(path)
        from .thumbnails import video_thumbnail
        return FileResponse(video_thumbnail(path, runtime.root / 'outputs/lan-thumbnails'))

    @router.post('/works/{identifier}/reference')
    def work_reference(identifier: str):
        work = runtime.store.get('works', identifier)
        if not work:
            raise HTTPException(404, '作品不存在')
        path = runtime.storage.work_file(work)
        if path is None:
            raise HTTPException(410, '作品文件已不存在')
        item = runtime.storage.material(work['sha256']) or runtime.storage.upload(
            path.read_bytes(), work['filename'], work['sha256'])
        return {**runtime.storage.public_material(item), 'media_type': work['media_type']}

    @router.delete('/works/{identifier}')
    def delete_shared_work(identifier: str, include_upscale: bool = False):
        with runtime.broker.lock, runtime.storage.lock:
            work = runtime.store.get('works', identifier)
            if not work and include_upscale:
                work = next((item for task in runtime.store.rows('tasks') if task['status'] in FINAL
                             for item in task.get('works', []) if item['id'] == identifier), None)
            if not work:
                raise HTTPException(404, '作品不存在')
            job_ids = {work['job_id']}
            if include_upscale and work['media_type'] == 'video' and not work.get('isUpscaleVariant'):
                for task in runtime.store.rows('tasks'):
                    if task['kind'] != 'upscale':
                        continue
                    payload = task['payload']
                    if payload.get('work_id') == identifier or not payload.get('work_id') and payload.get('filename') == work['filename']:
                        job_ids.add(task['id'])
                        if task['status'] not in FINAL:
                            runtime.broker.cancel(task['id'])
            works = runtime.store.rows('works')
            for item in works:
                if item['id'] == identifier or include_upscale and item['job_id'] in job_ids:
                    runtime.cleanup_work_source(item)
                    Path(item['local_path']).unlink(missing_ok=True)
                    runtime.store.delete('works', item['id'])
            remaining = {item['job_id'] for item in runtime.store.rows('works')}
            for job_id in job_ids - remaining:
                task = runtime.store.get('tasks', job_id)
                if task and task['status'] in FINAL:
                    runtime.store.delete('tasks', job_id)
            return {'deleted': True}

    from .lite_client_api import install_client_routes
    install_client_routes(router, runtime)
    app.include_router(router)
    from .lan_transfer import install_transfer
    install_transfer(app, runtime)

    @app.middleware('http')
    async def lan_views(request: Request, call_next):
        path, method = request.url.path, request.method
        internal = hmac.compare_digest(request.headers.get('x-minimax-lan-execute', ''), runtime.internal_key)
        try:
            if internal:
                return await call_next(request)
            if not runtime.listener_server:
                runtime.local_url = f"http://127.0.0.1:{request.scope.get('server', ('', 7860))[1]}"
            if runtime.worker_key:
                if path == '/api/lan/info' or path.startswith('/api/lan/worker/'):
                    runtime.guard_worker(request)
                elif path.startswith('/api/lan/') and path != '/api/lan/local/upscale-executions':
                    raise HTTPException(404, '当前设备仅提供集群算力执行')
                return await call_next(request)
            # 本地管理接口、身份发现与节点执行保持属于当前设备，连接后生成接口统一代理到服务器。
            local_path = path.startswith(('/api/lan/local/', '/api/lan/worker/')) or path in {'/api/lan/info', '/api/lan/session'}
            server = runtime.connected_server()
            if server and path.startswith(('/api/', '/outputs/')) and not local_path:
                body = await request.body()
                if method == 'PUT' and path.startswith('/api/lan/materials/'):
                    digest = path.rsplit('/', 1)[-1]
                    if hashlib.sha256(body).hexdigest() != digest:
                        raise ValueError('本地上传缓存校验失败')
                    runtime.storage.cache_dir.mkdir(parents=True, exist_ok=True)
                    (runtime.storage.cache_dir / digest).write_bytes(body)
                target = server
                def forward():
                    headers = {key: value for key, value in request.headers.items()
                               if key.lower() not in {'host', 'content-length', 'connection', 'origin', 'authorization', 'cookie', 'x-minimax-cluster-key', 'x-minimax-lan-execute'}}
                    headers['X-Minimax-Lan-Session'] = target['token']
                    url = target['base_url'] + path + ('?' + request.url.query if request.url.query else '')
                    req = urllib.request.Request(url, data=body if method not in {'GET', 'HEAD'} else None,
                                                 headers=headers, method=method)
                    try:
                        response = runtime.opener.open(req, timeout=180)
                    except urllib.error.HTTPError as exc:
                        response = exc
                    def chunks():
                        with response:
                            while chunk := response.read(1024 * 1024):
                                yield chunk
                    return StreamingResponse(chunks(), status_code=response.code,
                        headers={key: value for key, value in response.headers.items()
                                 if key.lower() in {'content-type', 'content-length', 'content-range', 'accept-ranges', 'content-disposition', 'cache-control', 'content-encoding', 'vary'}})
                return await asyncio.to_thread(forward)
            owner = runtime.session(request)
            # LAN 监听端口只接受连接、发现、共享算力，或已输入访问码的客户端。
            if request.scope.get('server', ('', 0))[1] == runtime.port and not ipaddress.ip_address(request.client.host).is_loopback:
                if not local_path and owner is None:
                    raise HTTPException(401, '请先使用访问码连接服务器')
            if owner:
                if path.startswith('/api/lan/local/'):
                    raise HTTPException(403, '客户机不能修改服务器设置')
                if method == 'POST' and path == '/api/workbench/command/get_assistant_settings':
                    return JSONResponse({'enabled': assistant_info(request)['enabled'], 'serverManaged': True})
                if method == 'POST' and path == '/api/workbench/command/chat_assistant_api':
                    payload = await request.json()
                    return JSONResponse(await asyncio.to_thread(runtime.assistants.chat, payload.get('request', {})))
                if method == 'POST' and path.startswith('/api/workbench/command/'):
                    command = path.rsplit('/', 1)[-1]
                    read_only = command in {'get_upscale_settings', 'get_external_models', 'companion_integration'}
                    payload = await request.json()
                    if command == 'workflow_center' and payload.get('request', {}).get('action', 'state') in {'state', 'hardware_policy', 'download_status', 'resource_content'}:
                        read_only = True
                    if read_only:
                        from .browser_settings import execute
                        return JSONResponse(await asyncio.to_thread(execute, command, payload, runtime.root))
                if method not in {'GET', 'HEAD', 'OPTIONS'} and (path.startswith('/api/workbench/command/') or path.startswith('/api/qwen-keys')):
                    if path != '/api/workbench/command/optimize_server_prompt':
                        raise HTTPException(403, '客户机只使用服务器配置，不能修改服务器助手')
                request.scope['client'] = ('127.0.0.1', request.client.port)
            own = owner or runtime.owner()
            if runtime.config.cluster_only and method == 'POST' and (
                owner is not None and path in {'/api/comfy/start', '/api/comfy/restart'}
                or path in {'/api/image-studio/atlas/jobs', '/api/clone/tasks/depth', '/api/clone/tasks/segment',
                            '/api/clone/openjutsu/tasks', '/api/clone/queue', '/api/clone/interval-batches'}
                or path.startswith('/api/image-studio/atlas/jobs/') and path.endswith(('/run', '/retry'))
                or path.startswith('/api/clone/openjutsu/tasks/') and path.endswith('/upscale')
                or path.startswith('/api/clone/interval-batches/') and path.endswith('/retry')
            ):
                raise HTTPException(409, '仅使用集群算力节点模式下，此操作无法在服务器本机执行')
            # 公共 API Key 的计费和作品隔离由原接口负责。
            if request.headers.get('authorization') and owner is None:
                if runtime.config.cluster_only and method == 'POST' and path in {
                    '/api/generate', '/api/generate-upload', '/api/image-studio/jobs',
                    '/api/image-studio/local-edits', '/v1/images/generations', '/v1/images/edits'
                }:
                    raise HTTPException(409, '请通过工作台或局域网协作提交集群生成任务')
                return await call_next(request)
            if method == 'DELETE' and path == '/api/job-history/failed':
                deleted = await asyncio.to_thread(runtime.broker.clear_abnormal_videos, owner and owner['device_id'])
                if owner is None:
                    response = await call_next(request)
                    if response.status_code != 200:
                        return response
                    data = json.loads(b''.join([part async for part in response.body_iterator]))
                    deleted.extend(data['deleted_ids'])
                deleted = list(dict.fromkeys(deleted))
                return JSONResponse({'deleted_ids': deleted, 'deleted_count': len(deleted)})
            enabled = (runtime.config.data['server_enabled'] or runtime.config.data['compute_enabled']
                       or runtime.config.data['works_directory'] or any(peer.get('compute_enabled') for peer in runtime.discovery.devices()))
            async def original_task(kind):
                response = await call_next(request)
                body = b''.join([part async for part in response.body_iterator])
                data = json.loads(body)
                if response.status_code < 300:
                    data = runtime.direct.capture(kind, data, own)
                return JSONResponse(data, status_code=response.status_code)
            if enabled and method == 'POST' and path in {'/api/generation-providers/image/jobs', '/api/generation-providers/video/jobs'}:
                return await original_task('image' if '/image/' in path else 'video')
            if enabled and method == 'POST' and path in {'/api/generate', '/api/generate-upload', '/api/image-studio/jobs', '/api/image-studio/local-edits', '/api/clone/tasks/generate', '/api/clone/tasks/generate-prepared', '/api/upscale'}:
                if path == '/api/generate-upload':
                    form = await request.form()
                    payload = {}
                    for key, value in form.multi_items():
                        if hasattr(value, 'read'):
                            item = {'filename': value.filename, 'data': base64.b64encode(await value.read()).decode()}
                            if key.startswith('reference_'):
                                payload.setdefault(key, []).append(item)
                            else:
                                payload[key] = item
                        else:
                            if key in ASSET_FIELDS and key.startswith('reference_'):
                                payload.setdefault(key, []).append(value)
                            else:
                                payload[key] = value
                    for key in ('steps', 'duration'):
                        if key in payload:
                            payload[key] = float(payload[key]) if key == 'duration' else int(payload[key])
                    if payload.get('prompt_plan'):
                        payload['prompt_plan'] = json.loads(payload['prompt_plan'])
                    payload['assistant_prepared'] = str(payload.get('assistant_prepared', '')).lower() == 'true'
                else:
                    payload = await request.json()
                kind = 'upscale' if path == '/api/upscale' else 'image-edit' if path.endswith('local-edits') else 'image' if 'image-studio' in path else 'clone' if '/clone/' in path else 'video'
                # 旧深度/区域克隆引用服务器本机的中间任务，继续由原流程执行，保持这些接口和资源关联。
                if kind == 'clone' and payload.get('input_mode') != 'materials':
                    if runtime.config.cluster_only:
                        raise HTTPException(409, '请使用素材参考模式，将克隆任务交给集群算力节点')
                    return await original_task('clone')
                if path.endswith('generate-prepared'):
                    payload['prepare_prompt'] = True
                item = await asyncio.to_thread(runtime.broker.create, kind, payload, own)
                return JSONResponse(item, status_code=202 if kind.startswith('image') else 200)
            match = re.fullmatch(r'/api/(jobs|image-studio/jobs|clone/tasks|upscale)/([^/]+)(/download)?', path)
            if match:
                row = runtime.store.get('tasks', match[2])
                if row:
                    if row['kind'] == 'upscale' and row['payload'].get('return_to_client') and row['owner_id'] != own['device_id']:
                        raise HTTPException(404, '超分任务不存在')
                    if method == 'DELETE':
                        return JSONResponse(runtime.broker.cancel(row['id']))
                    if method == 'GET' and match[3] and row.get('works'):
                        work = runtime.store.get('works', row['works'][0]['id'])
                        output = await asyncio.to_thread(runtime.storage.work_file, work) if work else None
                        if output is None:
                            raise HTTPException(410, '作品文件已不存在')
                        return FileResponse(output, filename=work['filename'])
                    if method == 'GET':
                        return JSONResponse(runtime.broker.present(row))
                kind = 'image' if match[1] == 'image-studio/jobs' else 'clone' if match[1] == 'clone/tasks' else 'video'
                direct = runtime.store.get('direct-tasks', kind + ':' + match[2])
                if direct and method == 'GET' and not match[3]:
                    response = await call_next(request)
                    body = b''.join([part async for part in response.body_iterator])
                    data = json.loads(body)
                    return JSONResponse(runtime.direct.decorate(data, direct) if response.status_code == 200 else data,
                                        status_code=response.status_code)
            reference = re.fullmatch(r'/api/image-studio/jobs/([^/]+)/references/(\d+)', path)
            if reference and method == 'GET':
                row = runtime.store.get('tasks', reference[1])
                if row and row['kind'] == 'image':
                    values = row['payload'].get('image', [])
                    value = values[int(reference[2])]
                    relative = urlsplit(value).path.removeprefix('/api/reference-input/')
                    return FileResponse(runtime.storage.input_dir / relative)
            image_match = re.fullmatch(r'/api/image-studio/images/([a-f0-9]+)(/file)?', path)
            if image_match:
                work = runtime.store.get('works', image_match[1])
                if work and work['media_type'] == 'image':
                    if method == 'GET':
                        return FileResponse(work['local_path']) if image_match[2] else JSONResponse(work)
                    if method == 'DELETE':
                        return JSONResponse(delete_shared_work(work['id']))
            if method == 'GET' and path in {'/api/jobs', '/api/job-history', '/api/image-studio/jobs', '/api/clone/tasks', '/api/works/page', '/api/works', '/api/image-studio/images'}:
                is_works = path.startswith('/api/works') or path == '/api/image-studio/images'
                collaboration = runtime.store.rows('works' if is_works else 'tasks')
                direct = runtime.direct.rows() if not is_works else []
                if not collaboration and not direct:
                    if is_works and request.query_params.get('mine') == 'true' and own['device_id'] != runtime.config.data['device_id']:
                        return JSONResponse({'items': [], 'total': 0, 'has_more': False})
                    return await call_next(request)
                response = await call_next(request)
                if response.status_code != 200:
                    return response
                body = b''.join([part async for part in response.body_iterator])
                data = json.loads(body)
                if path in {'/api/works/page', '/api/job-history'}:
                    data = await asyncio.to_thread(runtime.original_collection, path, request.query_params)
                if is_works:
                    key = 'images' if path == '/api/image-studio/images' else 'items'
                    node_names = {node['base_url']: node['device_name'] for node in runtime.configured_nodes()}
                    items = [{**item, 'source_name': node_names[item['source_node'].rstrip('/')]}
                             if item.get('source_node') and item['source_node'].rstrip('/') in node_names else item
                             for item in collaboration]
                    media = request.query_params.get('media_type', 'image' if key == 'images' else 'video')
                    if media == 'upscaled':
                        items = [item for item in items if item.get('isUpscaleVariant')]
                    elif media != 'all':
                        items = [item for item in items if item['media_type'] == media]
                    from .work_ratings import WorkRatings
                    ratings = WorkRatings(runtime.root / 'config/work-ratings.sqlite3').snapshot()
                    items = [{**item, 'rating': ratings.get(item['filename'], 0)} for item in items]
                    if request.query_params.get('rating') is not None:
                        rating = int(request.query_params['rating'])
                        items = [item for item in items if item['rating'] > 0] if rating == -1 else [item for item in items if item['rating'] == rating]
                    if request.query_params.get('mine') == 'true':
                        items = [item for item in items if item['owner_id'] == own['device_id']]
                        if own['device_id'] != runtime.config.data['device_id']:
                            data[key] = []
                    query = request.query_params.get('query', '').casefold()
                    if query:
                        items = [item for item in items if query in json.dumps(item, ensure_ascii=False).casefold()]
                    known_ids = {value for item in collaboration for value in (item['id'], item.get('source_image_id'))}
                    known_jobs = {value for item in collaboration for value in (item.get('job_id'), item.get('source_job_id'))}
                    known_names = {value for item in collaboration for value in (item.get('filename'), item.get('source_filename'))}
                    items += [item for item in data.get(key, []) if item.get('id') not in known_ids | known_jobs
                              and item.get('filename') not in known_names and not item.get('filename', '').startswith('lan-')]
                    items.sort(key=lambda item: item.get('created_at', 0), reverse=request.query_params.get('order') != 'asc')
                    offset, limit = int(request.query_params.get('offset', 0)), int(request.query_params.get('limit', 24))
                    data.update({key: items[offset:offset + limit] if path == '/api/works/page' else items,
                                 'total': len(items), 'has_more': offset + limit < len(items),
                                 'offset': offset, 'limit': limit, 'next_offset': offset + limit if offset + limit < len(items) else None})
                else:
                    kind = 'image' if 'image-studio' in path else 'clone' if '/clone/' in path else 'video'
                    key = 'jobs' if kind == 'image' else 'items'
                    items = runtime.broker.rows(kind)
                    if path == '/api/jobs':
                        items = [item for item in items if item['status'] not in FINAL]
                    ids = {row['id'] for row in runtime.store.rows('tasks')}
                    ids.update(row['raw_id'] for row in runtime.store.rows('workers') if row.get('raw_id'))
                    data[key] = items + [item for item in data.get(key, []) if item.get('id') not in ids]
                    direct_map = {item['id']: item for item in direct}
                    data[key] = [runtime.direct.decorate(item, direct_map[item['id']]) if item['id'] in direct_map else item for item in data[key]]
                    if kind == 'video':
                        upscales = runtime.broker.video_upscales()
                        for item in data[key]:
                            runtime.broker.attach_video_upscale(item, upscales)
                    if path == '/api/job-history':
                        # 启动迁移会为缺少生成元数据的归档副本创建 file: 历史。
                        # 只折叠有对应协作任务的副本，保留独立导入的视频。
                        history = data[key]
                        task_ids = {item['id'] for item in history if item.get('lan')}
                        aliases = set()
                        for work in runtime.store.rows('works'):
                            if work.get('job_id') not in task_ids or work.get('media_type') != 'video':
                                continue
                            aliases.add('file:' + work['filename'])
                            if not work.get('source_node') and work.get('source_filename'):
                                aliases.add('file:' + unquote(work['source_filename']))
                        history = [item for item in history if item['id'] not in aliases]
                        if request.query_params.get('status'):
                            history = [item for item in history if item['status'] == request.query_params['status']]
                        history.sort(key=lambda item: item['created_at'], reverse=request.query_params.get('order') != 'asc')
                        offset, limit = int(request.query_params.get('offset', 0)), int(request.query_params.get('limit', 100))
                        data.update(items=history[offset:offset + limit], total=len(history), has_more=offset + limit < len(history),
                                    next_offset=offset + limit if offset + limit < len(history) else None)
                        return JSONResponse(data)
                    data['total'] = len(data[key])
                return JSONResponse(data)
            return await call_next(request)
        except HTTPException as exc:
            return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
        except (ValueError, KeyError, OSError) as exc:
            return JSONResponse({'detail': str(exc)}, status_code=400)

    app.router.add_event_handler('startup', lambda: runtime.start(app))
    app.router.add_event_handler('shutdown', runtime.stop)
    return runtime
