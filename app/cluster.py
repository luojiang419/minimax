"""可选的 H3 多机队列：协调器持久化元数据，执行节点保留媒体。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, fields
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware

FINAL = frozenset({'done', 'error', 'canceled'})
ASSETS = ('first_frame', 'last_frame', 'reference_images', 'reference_videos', 'reference_audios', 'control_video')
LOG = logging.getLogger(__name__)


class ClusterUnavailable(RuntimeError):
    pass


class ClusterStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE IF NOT EXISTS cluster_jobs (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, payload TEXT NOT NULL, record TEXT NOT NULL, node TEXT, cancel INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0)')
            db.execute('CREATE TABLE IF NOT EXISTS cluster_catalog (node TEXT NOT NULL, id TEXT NOT NULL, record TEXT NOT NULL, PRIMARY KEY(node,id))')
            db.execute('CREATE TABLE IF NOT EXISTS cluster_peer_jobs (peer TEXT NOT NULL, id TEXT NOT NULL, record TEXT NOT NULL, PRIMARY KEY(peer,id))')
            db.execute('CREATE TABLE IF NOT EXISTS cluster_executions (id TEXT PRIMARY KEY, origin TEXT NOT NULL)')
            columns = {row[1] for row in db.execute('PRAGMA table_info(cluster_jobs)')}
            if 'queue_sequence' not in columns:
                db.execute('ALTER TABLE cluster_jobs ADD COLUMN queue_sequence INTEGER NOT NULL DEFAULT 0')
            db.execute('UPDATE cluster_jobs SET queue_sequence=rowid WHERE queue_sequence=0')

    @contextmanager
    def connect(self):
        with sqlite3.connect(self.path, timeout=30) as db:
            db.row_factory = sqlite3.Row
            yield db

    def submit(self, identifier, payload, *, entry_node=None, queue_node=None):
        # 请求 ID 绑定内容；不接受同一 ID 的不同任务。
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        canonical = dict(payload)
        def content_identity(asset):
            if isinstance(asset, dict) and asset.get('data'):
                return {'content_sha256': hashlib.sha256(base64.b64decode(asset['data'].split(',')[-1])).hexdigest()}
            return asset
        for key in ASSETS:
            if key in canonical:
                value = canonical[key]
                canonical[key] = [content_identity(v) for v in value] if isinstance(value, (list, tuple)) else content_identity(value)
        fingerprint = hashlib.sha256(json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        now = time.time()
        record = {**{k: v for k, v in payload.items() if k not in (*ASSETS, 'image_request', 'image_principal')}, 'id': identifier,
                  'status': 'queued', 'message': '等待集群 GPU 节点', 'created_at': now,
                  'updated_at': now, 'progress': 0, 'output': None, 'error': None,
                  'cluster': True, 'source_node': None}
        if entry_node is not None:
            record.update(entry_node=entry_node, queue_node=queue_node)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT fingerprint,record,queue_sequence FROM cluster_jobs WHERE id=?', (identifier,)).fetchone()
            if row:
                if row['fingerprint'] != fingerprint:
                    raise ValueError('请求 ID 已用于不同的生成内容')
                return dict(json.loads(row['record']), submission_sequence=row['queue_sequence'])
            sequence = db.execute('SELECT COALESCE(MAX(queue_sequence),0)+1 FROM cluster_jobs').fetchone()[0]
            now = time.time()
            record.update(submission_sequence=sequence, created_at=now, updated_at=now)
            db.execute('INSERT INTO cluster_jobs(id,fingerprint,payload,record,queue_sequence) VALUES(?,?,?,?,?)',
                       (identifier, fingerprint, encoded, json.dumps(record, ensure_ascii=False), sequence))
        return record

    def rows(self, include_deleted=False):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT * FROM cluster_jobs' + ('' if include_deleted else ' WHERE deleted=0') + ' ORDER BY queue_sequence,id')]

    def get(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT * FROM cluster_jobs WHERE id=? AND deleted=0', (identifier,)).fetchone()
            return dict(row) if row else None

    def update(self, identifier, record):
        with self.connect() as db:
            previous = db.execute('SELECT record,queue_sequence FROM cluster_jobs WHERE id=?', (identifier,)).fetchone()
            if previous is None:
                return
            record = dict(record, submission_sequence=previous['queue_sequence'])
            metadata = json.loads(previous['record'])
            for key in ('dispatch_order', 'dispatched_at', 'entry_node', 'queue_node'):
                if key in metadata:
                    record[key] = metadata[key]
            db.execute('UPDATE cluster_jobs SET record=? WHERE id=?', (json.dumps(record, ensure_ascii=False), identifier))

    def assign(self, identifier, node):
        with self.connect() as db:
            result = db.execute('UPDATE cluster_jobs SET node=? WHERE id=? AND node IS NULL AND cancel=0 AND deleted=0', (node, identifier))
            return result.rowcount == 1

    def cancel(self, identifier):
        with self.connect() as db:
            db.execute('UPDATE cluster_jobs SET cancel=1 WHERE id=?', (identifier,))

    def delete(self, identifier):
        with self.connect() as db:
            db.execute('UPDATE cluster_jobs SET deleted=1 WHERE id=?', (identifier,))

    def release(self, identifier, node):
        with self.connect() as db:
            db.execute('UPDATE cluster_jobs SET node=NULL WHERE id=? AND node=? AND cancel=0', (identifier, node))


class ClusterRuntime:
    def __init__(self, root, jobs, config, *, archive=None, prepare=None):
        self.root, self.jobs, self.config = Path(root), jobs, config
        self.node_id = str(config['node_id'])
        self.coordinator = True
        self.secret = str(config['secret'])
        if len(self.secret) < 32 or not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', self.node_id):
            raise ValueError('集群节点 ID 或密钥配置无效')
        self.nodes = {n['id']: n for n in config['nodes']}
        if len(self.nodes) != len(config['nodes']) or self.node_id not in self.nodes:
            raise ValueError('集群节点配置重复或缺少当前节点')
        for node in self.nodes.values():
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', node['id']):
                raise ValueError('集群节点 ID 无效')
            for address in [*node.get('urls', []), node['public_url']]:
                parsed = urlsplit(address)
                if parsed.scheme not in {'https', 'http'} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {'', '/'}:
                    raise ValueError('集群地址必须是无凭据的 HTTP/HTTPS 根地址')
                if parsed.scheme == 'http' and not config.get('allow_private_http', False):
                    raise ValueError('HTTP 内网传输需显式启用 allow_private_http')
        if config['coordinator_id'] not in self.nodes:
            raise ValueError('缺少协调器节点')
        if config.get('queue_node_id') and config['queue_node_id'] not in self.nodes:
            raise ValueError('全局队列节点不存在')
        self.archive, self.prepare = archive, prepare
        self.store = ClusterStore(self.root / 'outputs/cluster/jobs.sqlite3')
        self.health = {}
        self._catalog_at = {}
        self._selected = {}
        self._directory_sent = {}
        self._create_lock = threading.Lock()
        self._tick_lock = threading.Lock()
        self._dispatch_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix='cluster-peer')
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def authorized(self, request):
        value = request.headers.get('x-minimax-cluster-key', '')
        return hmac.compare_digest(value, self.secret)

    @property
    def queue_node_id(self):
        return self.config.get('queue_node_id') or self.node_id

    def enqueue(self, identifier, payload, entry_node=None):
        entry_node = entry_node or self.node_id
        if entry_node not in self.nodes:
            raise ValueError('任务入口节点不存在')
        if self.queue_node_id == self.node_id:
            return self.store.submit(identifier, payload, entry_node=entry_node, queue_node=self.node_id)
        record = self._request(self.queue_node_id, 'POST', '/api/cluster/internal/submit',
            {'id': identifier, 'payload': payload, 'entry_node': entry_node}, timeout=180)
        # 入口立即可见，随后以全局队列的完整快照更新；不在入口创建第二份待派发任务。
        cached = dict(self.present(record, record.get('source_node')), origin_node=self.queue_node_id)
        with self.store.connect() as db:
            db.execute('INSERT OR REPLACE INTO cluster_peer_jobs(peer,id,record) VALUES(?,?,?)',
                       (self.queue_node_id, identifier, json.dumps(cached, ensure_ascii=False)))
        return record

    def guard(self, request):
        if not self.authorized(request):
            raise HTTPException(401, '集群节点鉴权失败')

    def _request(self, node_id, method, path, data=None, timeout=12):
        node = self.nodes[node_id]
        candidates = list(dict.fromkeys([*node.get('urls', []), node['public_url']]))
        # 内网优先；失败地址短暂退避，避免每次状态查询等待连接超时。
        selected = self._selected.get(node_id)
        if selected and time.monotonic() - selected[1] < 60:
            candidates = [selected[0], *[u for u in candidates if u != selected[0]]]
        for base in candidates:
            headers = {'X-Minimax-Cluster-Key': self.secret, 'Content-Type': 'application/json'}
            try:
                # 每个候选必须验证身份，防止相同容器私网地址误连其他机器。
                probe = urllib.request.Request(base.rstrip('/') + '/api/cluster/internal/health', headers=headers)
                with self._opener.open(probe, timeout=min(timeout, 3)) as response:
                    identity = json.load(response)
                if identity.get('node_id') != node_id:
                    continue
                self._selected[node_id] = (base, time.monotonic())
                if path == '/api/cluster/internal/health':
                    return identity
                raw = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
                req = urllib.request.Request(base.rstrip('/') + path, data=raw, method=method, headers=headers)
                with self._opener.open(req, timeout=timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as exc:
                if exc.code in {400, 404, 409, 410, 422}:
                    try:
                        detail = json.load(exc).get('detail', '节点拒绝请求')
                    except (ValueError, AttributeError):
                        detail = '节点拒绝请求'
                    raise HTTPException(exc.code, detail) from exc
            except (OSError, ValueError):
                continue
        raise ClusterUnavailable(f'节点 {node_id} 暂不可达，任务将保留并等待恢复')

    def rpc(self, method, path, data=None):
        return self._request(self.node_id, method, path, data, timeout=120 if method == 'POST' else 12)

    def pack(self, payload):
        from .config import COMFY_INPUT_DIR
        root = COMFY_INPUT_DIR.resolve()
        def asset(value):
            if not value or isinstance(value, dict) or str(value).startswith('data:'):
                return value
            normalized = str(value).replace('\\', '/')
            remote = re.fullmatch(r'(?:/api/reference-input/)?cluster-([A-Za-z0-9_-]+?)--/(.+)', normalized)
            if remote:
                node, relative = remote.groups()
                url = self.media_target(node, '/api/reference-input/' + quote(relative, safe='/'))
                with self._opener.open(url, timeout=30) as response:
                    content = response.read(256 * 1024 * 1024 + 1)
                if len(content) > 256 * 1024 * 1024:
                    raise ValueError('单份集群参考素材不能超过 256MB')
                return {'filename': relative.rsplit('/', 1)[-1], 'data': base64.b64encode(content).decode()}
            if normalized.startswith('/api/reference-input/'):
                normalized = unquote(normalized[len('/api/reference-input/'):])
            path = Path(normalized)
            path = path.resolve() if path.is_absolute() else (root / path).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError('参考素材不在当前节点的输入目录中')
            if path.stat().st_size > 256 * 1024 * 1024:
                raise ValueError('单份集群参考素材不能超过 256MB')
            return {'filename': path.name, 'data': base64.b64encode(path.read_bytes()).decode()}
        result = dict(payload)
        for key in ASSETS:
            if key in result:
                result[key] = [asset(v) for v in result[key]] if isinstance(result[key], (list, tuple)) else asset(result[key])
        return result

    def submit(self, payload, request_id=None):
        identifier = str(uuid.UUID(request_id)) if request_id else str(uuid.uuid4())
        packed = self.pack(payload)
        if self.coordinator:
            return self.enqueue(identifier, packed)
        return self.rpc('POST', '/api/cluster/internal/submit', {'id': identifier, 'payload': packed})

    def create(self, payload, *, request_id=None):
        from .jobs import Job
        from .h3_workflow import sanitize_request
        sanitize_request({**payload, 'steps': payload.get('steps') if payload.get('steps') is not None else 12})
        request_id = request_id or payload.get('request_id')
        record = self.submit({k: v for k, v in payload.items() if k != 'request_id'}, request_id)
        return Job(**{f.name: record[f.name] for f in fields(Job) if f.name in record})

    def get_record(self, identifier):
        if not self.coordinator:
            return self.rpc('GET', '/api/cluster/internal/record/' + quote(identifier, safe='')).get('job')
        if identifier.startswith('node:'):
            parts = identifier.split(':', 2)
            if len(parts) == 3:
                with self.store.connect() as db:
                    row = db.execute('SELECT record FROM cluster_catalog WHERE node=? AND id=?', (parts[1], parts[2])).fetchone()
                if row:
                    record = self.present(json.loads(row['record']), parts[1])
                    return dict(record, id=identifier, source_job_id=parts[2])
            return None
        row = self.store.get(identifier)
        if row:
            record = dict(self.present(json.loads(row['record']), row['node']), origin_node=self.node_id,
                          submission_sequence=row['queue_sequence'])
            if record.get('_cluster_kind') == 'image':
                record = next((j for j in self.federated_records() if j['id'] == identifier), record)
            return record
        if self.queue_node_id != self.node_id:
            try:
                queued = self._request(self.queue_node_id, 'GET', '/api/cluster/internal/record/' + quote(identifier, safe='')).get('job')
                if queued:
                    return queued
            except ClusterUnavailable:
                pass  # 已执行的本机任务仍可查看；新提交不会绕过全局队列。
        image = self.images.local(identifier) if getattr(self, 'images', None) else None
        if image:
            with self.store.connect() as db:
                execution = db.execute('SELECT origin FROM cluster_executions WHERE id=?', (identifier,)).fetchone()
            return dict(self.present(image, self.node_id), origin_node=execution['origin'] if execution else self.node_id)
        local = self.jobs.get(identifier)
        if local:
            with self.store.connect() as db:
                row = db.execute('SELECT origin FROM cluster_executions WHERE id=?', (identifier,)).fetchone()
            return dict(self.present(asdict(local), self.node_id), origin_node=row['origin'] if row else self.node_id)
        return next((r for r in self.federated_records() if r['id'] == identifier), None)

    def records(self):
        if not self.coordinator:
            return self.rpc('GET', '/api/cluster/internal/records')['items']
        items = [dict(self.present(json.loads(row['record']), row['node']), origin_node=self.node_id,
                      submission_sequence=row['queue_sequence']) for row in self.store.rows()]
        queue = sorted((item for item in items if item['status'] == 'queued'), key=lambda j: j['submission_sequence'])
        for index, item in enumerate(queue):
            item.update(queue_position=index + 1, jobs_ahead=index)
        return items

    def export_records(self):
        items = {j['id']: j for j in self.records()}
        with self.store.connect() as db:
            origins = {r['id']: r['origin'] for r in db.execute('SELECT * FROM cluster_executions')}
            deleted = {r['id'] for r in db.execute('SELECT id FROM cluster_jobs WHERE deleted=1')}
        if getattr(self, 'images', None):
            from .cluster_images import normalize
            for record in self.images.studio.list('jobs', limit=10000):
                if record['id'] not in deleted:
                    items[record['id']] = {**items.get(record['id'], {}), **self.present(normalize(record), self.node_id),
                                           'origin_node': origins.get(record['id'], self.node_id)}
        offset = 0
        while True:
            page = self.jobs.list_job_history(offset=offset, limit=100)
            for record in page['items']:
                if record['id'] in deleted:
                    continue
                existing = items.get(record['id'])
                if existing is None or (record.get('updated_at') or 0) > (existing.get('updated_at') or 0):
                    items[record['id']] = {**(existing or {}), **self.present(record, self.node_id),
                                           'origin_node': origins.get(record['id'], self.node_id)}
            if not page.get('has_more'):
                break
            offset += 100
        return list(items.values())

    def federated_records(self):
        items = {j['id']: j for j in self.export_records()}
        with self.store.connect() as db:
            for row in db.execute('SELECT record FROM cluster_peer_jobs'):
                record = json.loads(row['record'])
                existing = items.get(record['id'])
                if existing is None or (record.get('updated_at') or 0) > (existing.get('updated_at') or 0):
                    items[record['id']] = {**(existing or {}), **record}
                else:
                    items[record['id']] = {**record, **existing}
        for record in items.values():
            node = self.nodes.get(record.get('source_node'))
            if node:
                record.update(source_name=node.get('name', node['id']), source_code=node.get('code', node['id']))
        return list(items.values())

    def sync_peer(self, node_id):
        try:
            snapshot = self._request(node_id, 'GET', '/api/cluster/internal/export')
        except HTTPException as exc:
            if exc.status_code == 404:
                return
            raise
        if getattr(self, 'directory', None) and snapshot.get('directory'):
            self.directory.merge(snapshot['directory'])
            outgoing = self.directory.snapshot()
            fingerprint = hashlib.sha256(json.dumps(outgoing, sort_keys=True).encode()).hexdigest()
            if self._directory_sent.get(node_id) != fingerprint:
                self._request(node_id, 'POST', '/api/cluster/internal/merge', outgoing)
                self._directory_sent[node_id] = fingerprint
        with self.store.connect() as db:
            db.execute('DELETE FROM cluster_peer_jobs WHERE peer=?', (node_id,))
            db.executemany('INSERT INTO cluster_peer_jobs(peer,id,record) VALUES(?,?,?)',
                           [(node_id, r['id'], json.dumps(r, ensure_ascii=False)) for r in snapshot.get('items', [])])

    def present(self, record, node_id):
        result = dict(record, cluster=True, source_node=node_id)
        if node_id:
            result['source_name'] = self.nodes[node_id].get('name', node_id)
            result['source_code'] = self.nodes[node_id].get('code', node_id)
            if record.get('_cluster_kind') == 'image':
                result['images'] = [dict(image, source_node=node_id, source_name=result['source_name'],
                    url=f"/api/image-studio/images/{image['id']}/file") for image in record.get('images', [])]
                return result
            for key in ASSETS:
                if result.get(key):
                    def ref(value):
                        return 'cluster-' + node_id + '--/' + str(value).lstrip('/')
                    result[key] = [ref(v) for v in result[key]] if isinstance(result[key], (tuple, list)) else ref(result[key])
            if result.get('output'):
                filename = unquote(str(result['output']).split('/')[-1])
                result['source_filename'] = filename
                result['filename'] = f'cluster-{node_id}--{filename}'
                result['output'] = '/outputs/' + quote(result['filename'])
                result['output_available'] = record.get('output_available', True)
                result['has_metadata'] = True
                result['media_type'] = 'video'
        return result

    def catalog(self):
        with self.store.connect() as db:
            rows = db.execute('SELECT * FROM cluster_catalog').fetchall()
            known = {r['id'] for r in db.execute('SELECT id FROM cluster_jobs')}
        result = []
        for row in rows:
            if row['id'] in known:
                continue
            record = self.present(json.loads(row['record']), row['node'])
            result.append(dict(record, id=f'node:{row["node"]}:{row["id"]}', source_job_id=row['id']))
        return result

    def inventory(self):
        items, offset = [], 0
        while True:
            page = self.jobs.page_works(offset=offset, limit=200)
            items.extend(page['items'])
            if not page['has_more']:
                return items
            offset += 200

    def cancel(self, identifier):
        if not self.coordinator:
            return self.rpc('POST', '/api/cluster/internal/cancel/' + quote(identifier, safe=''))
        row = self.store.get(identifier)
        if not row:
            remote = self.get_record(identifier)
            origin = remote.get('origin_node') if remote else None
            if origin and origin != self.node_id:
                return self._request(origin, 'POST', '/api/cluster/internal/cancel/' + quote(identifier, safe=''))
            if getattr(self, 'images', None) and self.images.local(identifier):
                return self.present(self.images.cancel_local(identifier), self.node_id)
            local = self.jobs.cancel(identifier)
            if local:
                return self.present(asdict(local), self.node_id)
            raise HTTPException(404, '集群任务不存在')
        record = json.loads(row['record'])
        if record['status'] in FINAL:
            return self.present(record, row['node'])
        self.store.cancel(identifier)
        if not row['node']:
            record.update(status='canceled', message='已取消', updated_at=time.time())
            self.store.update(identifier, record)
        else:
            record['message'] = '已请求取消，等待执行节点确认'
            self.store.update(identifier, record)
        return self.present(record, row['node'])

    def local_health(self):
        node = self.nodes[self.node_id]
        # 无卡协调器永远不占执行槽；已有单机队列也计入负载。
        active = self.active_executions()
        image_count = (sum(j['status'] == 'completed' for j in self.images.studio.list('jobs', limit=10000))
                       if getattr(self, 'images', None) else 0)
        slots, free, cards = self._execution_capacity(node, len(active))
        ready = bool(node.get('gpu')) and node.get('enabled', True) and not node.get('deleted') and (
            bool(slots) if cards else self.jobs._comfy._is_ready())
        return {'node_id': self.node_id, 'protocol': 1, 'gpu': bool(node.get('gpu')),
                'job_kinds': ['video', 'image'] if getattr(self, 'images', None) else ['video'],
                'fifo_gpu_start': isinstance(getattr(getattr(self.jobs, 'gpu_pool', None), 'devices', None), list)
                                  and bool(self.jobs.gpu_pool.devices),
                'public_url': node['public_url'], 'mesh': True,
                'ready': ready, 'active_ids': [j['id'] for j in active],
                'generated_count': self.jobs.completed_since(0) + image_count,
                'slots': slots, 'free_slots': free if ready else 0, **({'gpu_workers': cards} if cards else {})}

    def active_executions(self):
        active = self.jobs.list_active_jobs()
        if getattr(self, 'images', None):
            active += [j for j in self.images.studio.list('jobs', limit=10000) if j['status'] in {'queued', 'running'}]
        return active

    def execution(self, identifier):
        image = self.images.local(identifier) if getattr(self, 'images', None) else None
        if image:
            return image
        job = self.jobs.get(identifier)
        return asdict(job) if job else None

    def _execution_capacity(self, node, active_count):
        pool = getattr(self.jobs, 'gpu_pool', None)
        if pool is not None and pool.enabled is True:
            cards = pool.snapshot()
            slots = sum(card['state'] != 'offline' for card in cards)
            free = min(sum(card['state'] == 'idle' for card in cards), slots - active_count)
            return slots, max(0, free), cards
        slots = max(1, min(16, int(node.get('slots', 1))))
        return slots, max(0, slots - active_count), []

    def execute(self, identifier, payload):
        # 锁贯穿“检查持久记录→创建”，HTTP 超时后用相同 ID 查询/重试。
        with self._create_lock:
            existing = self.execution(identifier)
            if existing:
                return existing
            if not self.nodes[self.node_id].get('gpu'):
                raise HTTPException(409, '当前节点禁止执行 GPU 任务')
            _, free, _ = self._execution_capacity(self.nodes[self.node_id], len(self.active_executions()))
            if not free:
                raise HTTPException(409, '执行槽已满')
            origin = payload.get('_cluster_origin', self.node_id)
            payload = {k: v for k, v in payload.items() if k != '_cluster_origin'}
            with self.store.connect() as db:
                db.execute('INSERT OR IGNORE INTO cluster_executions(id,origin) VALUES(?,?)', (identifier, origin))
            if payload.get('_cluster_kind') == 'image':
                if not getattr(self, 'images', None):
                    raise HTTPException(422, '当前节点未启用图片生成')
                return self.images.execute(identifier, payload)
            archived = self.archive(payload) if self.archive else payload
            prepared = self.prepare(archived) if self.prepare else archived
            try:
                return asdict(self.jobs.create(prepared, request_id=identifier))
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

    def _sync_node(self, node_id, dispatch=True):
        try:
            node = self.nodes.get(node_id)
            if not node:
                return
            if node.get('pending') and getattr(self, 'directory', None):
                self.directory.provision(node_id)
            health = self.local_health() if node_id == self.node_id else self._request(node_id, 'GET', '/api/cluster/internal/health')
            self.health[node_id] = {**health, 'online': True, 'checked_at': time.time(),
                                    'transport': self._selected.get(node_id, ('local', 0))[0]}
            if node_id != self.node_id:
                self.sync_peer(node_id)
        except (ClusterUnavailable, OSError, ValueError, HTTPException):
            self.health[node_id] = {'node_id': node_id, 'online': False, 'checked_at': time.time()}
            return
        rows = [r for r in self.store.rows() if r['node'] == node_id and json.loads(r['record'])['status'] not in FINAL]
        for row in rows:
            identifier = row['id']
            try:
                if node_id == self.node_id:
                    record = self.execution(identifier)
                else:
                    record = self._request(node_id, 'GET', '/api/cluster/internal/job/' + identifier).get('job')
                if record is None:
                    if row['cancel']:
                        # 必须先在执行端落一个取消墓碑，阻止在途的 execute 再启动。
                        record = self._worker_cancel(node_id, identifier)
                elif row['cancel'] and record['status'] not in FINAL:
                    record = self._worker_cancel(node_id, identifier)
                if record:
                    record['created_at'] = json.loads(row['record'])['created_at']
                    record.setdefault('dispatch_order', row['queue_sequence'])
                    record.setdefault('dispatched_at', time.time())
                    self.store.update(identifier, record)
                    if record['status'] in FINAL:
                        # 成片从不复制；完成后释放请求体中暂存的参考素材。
                        with self.store.connect() as db:
                            db.execute("UPDATE cluster_jobs SET payload='{}' WHERE id=?", (identifier,))
            except ClusterUnavailable:
                break
            except HTTPException as exc:
                if exc.status_code == 409 and exc.detail == '执行槽已满':
                    self.store.release(identifier, node_id)
                    record = json.loads(row['record'])
                    record.update(message='等待空闲执行节点', updated_at=time.time())
                    self.store.update(identifier, record)
                    return
                if exc.status_code in {400, 422}:
                    record = json.loads(row['record'])
                    record.update(status='error', error=str(exc.detail), message='执行节点拒绝任务', updated_at=time.time())
                    self.store.update(identifier, record)
        if node_id != self.node_id and time.monotonic() - self._catalog_at.get(node_id, 0) >= 30:
            try:
                inventory = self._request(node_id, 'GET', '/api/cluster/internal/inventory')['items']
                with self.store.connect() as db:
                    db.execute('DELETE FROM cluster_catalog WHERE node=?', (node_id,))
                    db.executemany('INSERT INTO cluster_catalog(node,id,record) VALUES(?,?,?)',
                                   [(node_id, j['id'], json.dumps(j, ensure_ascii=False)) for j in inventory])
                self._catalog_at[node_id] = time.monotonic()
            except ClusterUnavailable:
                pass
        if dispatch:
            self._dispatch_pending()

    def _node_capacity(self, node_id):
        health = self.health.get(node_id, {})
        node = self.nodes[node_id]
        if (not health.get('online') or not health.get('ready') or not node.get('gpu')
                or not node.get('enabled', True) or node.get('deleted')):
            return 0, 0
        active = [r for r in self.store.rows() if r['node'] == node_id and json.loads(r['record'])['status'] not in FINAL]
        external = set(health.get('active_ids', [])) - {r['id'] for r in active}
        slots = int(health.get('slots', 1))
        used = len(active) + len(external)
        free = min(slots - used, health.get('free_slots', slots))
        return max(0, free), used / max(1, slots)

    def _gpu_started(self, node_id, record):
        if record['status'] in FINAL:
            return True
        if self.health.get(node_id, {}).get('fifo_gpu_start'):
            return record.get('gpu_index') is not None and record.get('started_at') is not None
        return record['status'] == 'running' or record.get('started_at') is not None

    def _dispatch_pending(self):
        # 一个入口只有一个派发者。节点探测可并行，出队、投递及开始确认保持FIFO。
        if self.queue_node_id != self.node_id:
            return
        if not self._dispatch_lock.acquire(blocking=False):
            return
        try:
            for row in self.store.rows():
                record = json.loads(row['record'])
                if row['cancel'] or record['status'] in FINAL:
                    continue
                node_id = row['node']
                if node_id and self._gpu_started(node_id, record):
                    continue
                # 已接收但仍在准备资源/等待GPU的队首不允许被后续任务越过。
                if record.get('dispatch_order') is not None:
                    return
                if not node_id:
                    kind = record.get('_cluster_kind', 'video')
                    available = []
                    for index, candidate in enumerate(self.nodes):
                        free, load = self._node_capacity(candidate)
                        if free and kind in self.health.get(candidate, {}).get('job_kinds', ['video']):
                            available.append((load, index, candidate))
                    if not available:
                        return
                    node_id = min(available)[2]
                    if not self.store.assign(row['id'], node_id):
                        return
                if not self.health.get(node_id, {}).get('online') or not self.health[node_id].get('ready'):
                    return
                try:
                    payload = {**json.loads(row['payload']), '_cluster_origin': self.node_id}
                    accepted = (self.execute(row['id'], payload) if node_id == self.node_id else
                                self._request(node_id, 'POST', '/api/cluster/internal/execute/' + row['id'], payload, timeout=180))
                    accepted.update(created_at=record['created_at'], dispatch_order=row['queue_sequence'], dispatched_at=time.time())
                    self.store.update(row['id'], accepted)
                    if not self._gpu_started(node_id, accepted):
                        return
                except ClusterUnavailable:
                    # 结果未知时保留原分配，确认队首状态后才继续派发。
                    return
                except HTTPException as exc:
                    if exc.status_code == 409 and exc.detail == '执行槽已满':
                        self.store.release(row['id'], node_id)
                        record.update(message='等待空闲执行节点', updated_at=time.time())
                        self.store.update(row['id'], record)
                        return
                    if exc.status_code in {400, 422}:
                        record.update(status='error', error=str(exc.detail), message='执行节点拒绝任务', updated_at=time.time())
                        self.store.update(row['id'], record)
                        continue
                    raise
        finally:
            self._dispatch_lock.release()

    def _worker_cancel(self, node_id, identifier):
        row = self.store.get(identifier)
        image = bool(row and json.loads(row['record']).get('_cluster_kind') == 'image')
        if node_id != self.node_id:
            if image:
                return self._request(node_id, 'POST', '/api/cluster/internal/image-cancel/' + identifier, {'record': json.loads(row['record'])})
            return self._request(node_id, 'POST', '/api/cluster/internal/worker-cancel/' + identifier)
        if image:
            with self._create_lock:
                return self.images.cancel_local(identifier, json.loads(row['record']))
        return self.worker_cancel(identifier)

    def worker_cancel(self, identifier):
        with self._create_lock:
            if getattr(self, 'images', None):
                local = self.images.local(identifier)
                if local:
                    return self.images.cancel_local(identifier)
            job = self.jobs.cancel(identifier)
            if job:
                return asdict(job)
            from .jobs import Job
            record = asdict(Job(id=identifier, status='canceled', message='接收前已取消'))
            self.jobs._store.save(record)
            return record

    def tick(self):
        if not self.coordinator or not self._tick_lock.acquire(blocking=False):
            return
        try:
            futures = [self._pool.submit(self._sync_node, identifier, False) for identifier in self.nodes]
            for future in futures:
                try:
                    future.result()
                except Exception:
                    LOG.exception('集群节点同步失败')
            self._dispatch_pending()
        finally:
            self._tick_lock.release()

    def start(self):
        if self._thread is None:
            def run():
                while not self._stop.is_set():
                    try:
                        self.tick()
                    except (ClusterUnavailable, OSError, ValueError):
                        pass
                    self._stop.wait(2)
            self._thread = threading.Thread(target=run, daemon=True, name='cluster-scheduler')
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def media_target(self, node, path):
        if node not in self.nodes or '..' in unquote(path).split('/') or not path.startswith(('/outputs/', '/api/work-thumbnail/', '/api/reference-input/', '/api/image-studio/images/')):
            raise HTTPException(404, '集群媒体路径无效')
        return self.nodes[node]['public_url'].rstrip('/') + path


def install_cluster(app, jobs, *, root, archive, prepare, image_studio=None, work_ratings=None, service_uptime=None):
    path = Path(root) / 'config/cluster.json'
    if not path.exists():
        return None
    config = json.loads(path.read_text(encoding='utf-8-sig'))
    if not config.get('enabled'):
        return None
    runtime = ClusterRuntime(root, jobs, config, archive=archive, prepare=prepare)
    runtime.image_studio, runtime.work_ratings = image_studio, work_ratings
    if image_studio is not None:
        from .cluster_images import install as install_images
        install_images(app, runtime, image_studio)
    app.state.cluster = runtime
    from .cluster_management import install_management
    install_management(app, runtime)

    @app.get('/api/cluster/internal/health')
    def health(request: Request):
        runtime.guard(request)
        return runtime.local_health()

    @app.post('/api/cluster/internal/submit')
    def submit(request: Request, payload: dict):
        runtime.guard(request)
        if not runtime.coordinator:
            raise HTTPException(409, '当前节点不是协调器')
        try:
            return runtime.enqueue(str(uuid.UUID(payload['id'])), payload['payload'], payload.get('entry_node'))
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get('/api/cluster/internal/record/{identifier}')
    def record(request: Request, identifier: str):
        runtime.guard(request)
        return {'job': runtime.get_record(identifier)}

    @app.get('/api/cluster/internal/records')
    def records(request: Request):
        runtime.guard(request)
        return {'items': runtime.records()}

    @app.get('/api/cluster/internal/inventory')
    def inventory(request: Request):
        runtime.guard(request)
        return {'items': runtime.inventory()}

    @app.get('/api/cluster/internal/export')
    def export_records(request: Request):
        runtime.guard(request)
        return {'items': runtime.export_records(), 'directory': runtime.directory.snapshot()}

    @app.post('/api/cluster/internal/execute/{identifier}')
    def execute(request: Request, identifier: str, payload: dict):
        runtime.guard(request)
        try:
            return runtime.execute(str(uuid.UUID(identifier)), payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/api/cluster/internal/job/{identifier}')
    def worker_job(request: Request, identifier: str):
        runtime.guard(request)
        return {'job': runtime.execution(identifier)}

    @app.post('/api/cluster/internal/cancel/{identifier}')
    def cancel(request: Request, identifier: str):
        runtime.guard(request)
        return runtime.cancel(identifier)

    @app.post('/api/cluster/internal/worker-cancel/{identifier}')
    def worker_cancel(request: Request, identifier: str):
        runtime.guard(request)
        return runtime.worker_cancel(str(uuid.UUID(identifier)))

    @app.get('/api/cluster/status')
    def cluster_status():
        if not runtime.coordinator:
            return runtime.rpc('GET', '/api/cluster/internal/status')
        return status_data()

    def status_data():
        items = runtime.federated_records()
        return {'enabled': True, 'mode': 'mesh', 'node_id': runtime.node_id,
                'queue_node_id': runtime.queue_node_id,
                'queue_order': 'global_fifo' if runtime.config.get('queue_node_id') else 'entry_fifo',
                'nodes': [{'id': n['id'], 'name': n.get('name', n['id']), 'gpu': bool(n.get('gpu')), **runtime.health.get(n['id'], {})} for n in runtime.nodes.values()],
                'queued': sum(j['status'] == 'queued' for j in items), 'running': sum(j['status'] == 'running' for j in items)}

    @app.get('/api/cluster/internal/status')
    def internal_status(request: Request):
        runtime.guard(request)
        return status_data()

    # Web 的所有入口沿用原任务/作品协议；媒体使用虚拟文件名解决同名冲突。
    @app.middleware('http')
    async def cluster_views(request, call_next):
        path, method = request.url.path, request.method
        try:
            if getattr(runtime, 'image_clone', False) and not path.startswith('/api/cluster/internal/'):
                await asyncio.to_thread(runtime.directory.adopt_public_identity, str(request.base_url))
            match = re.fullmatch(r'/(outputs|api/work-thumbnail)/cluster-([A-Za-z0-9_-]+?)--(.+)', path)
            if method in {'GET', 'HEAD'} and match:
                target = '/' + match[1] + '/' + quote(match[3], safe='')
                return RedirectResponse(runtime.media_target(match[2], target), status_code=307, headers={'Cache-Control': 'no-store'})
            match = re.fullmatch(r'/api/cluster/reference/([^/]+)/(.+)', path)
            if method in {'GET', 'HEAD'} and match:
                return RedirectResponse(runtime.media_target(match[1], '/api/reference-input/' + quote(match[2], safe='/')), status_code=307)
            match = re.fullmatch(r'/api/reference-input/cluster-([A-Za-z0-9_-]+?)--/(.+)', path)
            if method in {'GET', 'HEAD'} and match:
                return RedirectResponse(runtime.media_target(match[1], '/api/reference-input/' + quote(match[2], safe='/')), status_code=307)
            match = re.fullmatch(r'/api/cluster/image/([^/]+)/([A-Za-z0-9_-]+)', path)
            if method in {'GET', 'HEAD'} and match:
                return RedirectResponse(runtime.media_target(match[1], '/api/image-studio/images/' + match[2] + '/file'), status_code=307)
            relevant = path in {'/api/status', '/api/preflight', '/api/comfy/control', '/api/jobs', '/api/job-history', '/api/works', '/api/works/page', '/api/videos', '/api/job-stats'} or path.startswith(('/api/jobs/', '/api/works/'))
            if not relevant:
                return await call_next(request)
            # 中间件新增的短路响应同样保留现有显式 API Key 校验。
            if 'authorization' in request.headers:
                from starlette.concurrency import run_in_threadpool
                if runtime.image_studio is not None:
                    principal = await run_in_threadpool(runtime.image_studio.keys.principal, request)
                    # 图片 API Key 的作品隔离继续由原接口处理。
                    if principal.role == 'api' and path == '/api/works/page' and request.query_params.get('media_type') in {'all', 'image'}:
                        return await call_next(request)
            match = re.fullmatch(r'/api/jobs/([^/]+)(/download)?', path)
            if match:
                item = await asyncio.to_thread(runtime.get_record, match[1])
                if item:
                    if method == 'DELETE':
                        return JSONResponse(await asyncio.to_thread(runtime.cancel, match[1]))
                    if method == 'GET' and match[2]:
                        if not item.get('output'):
                            raise HTTPException(409, '任务尚未生成可下载文件')
                        return RedirectResponse(runtime.media_target(item['source_node'], '/outputs/' + quote(item['source_filename'])), status_code=307)
                    if method == 'GET':
                        return JSONResponse(item)
            if method == 'GET' and path in {'/api/status', '/api/preflight', '/api/comfy/control', '/api/jobs', '/api/job-history', '/api/works', '/api/works/page', '/api/videos', '/api/job-stats'}:
                # worker 统一从协调器获取视图，避免本机已执行任务重复出现。
                if not runtime.coordinator:
                    view = await asyncio.to_thread(runtime.rpc, 'POST', '/api/cluster/internal/view', {'path': path, 'query': dict(request.query_params)})
                else:
                    view = await asyncio.to_thread(build_view, runtime, path, dict(request.query_params))
                if path == '/api/status' and service_uptime is not None:
                    view['uptime_seconds'] = service_uptime()
                return JSONResponse(view)
            if method == 'DELETE' and path.startswith('/api/works/'):
                identifier = path[len('/api/works/'):]
                item = await asyncio.to_thread(runtime.get_record, identifier)
                if item:
                    if not runtime.coordinator:
                        return JSONResponse(await asyncio.to_thread(runtime.rpc, 'POST', '/api/cluster/internal/delete/' + quote(identifier, safe='')))
                    return JSONResponse(await asyncio.to_thread(delete_cluster_work, runtime, identifier))
            return await call_next(request)
        except HTTPException as exc:
            return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
        except ClusterUnavailable as exc:
            return JSONResponse({'detail': str(exc)}, status_code=503, headers={'Retry-After': '5'})
        except ValueError as exc:
            return JSONResponse({'detail': str(exc)}, status_code=400)

    @app.post('/api/cluster/internal/view')
    def view(request: Request, payload: dict):
        runtime.guard(request)
        if not runtime.coordinator:
            raise HTTPException(409, '当前节点不是协调器')
        return build_view(runtime, payload['path'], payload.get('query', {}))

    @app.post('/api/cluster/internal/delete/{identifier}')
    def delete(request: Request, identifier: str):
        runtime.guard(request)
        return delete_cluster_work(runtime, identifier)

    @app.post('/api/cluster/internal/worker-delete/{identifier}')
    def worker_delete(request: Request, identifier: str):
        runtime.guard(request)
        return {'deleted': delete_worker_work(jobs, identifier)}

    app.router.add_event_handler('startup', runtime.start)
    app.router.add_event_handler('shutdown', runtime.stop)
    app.add_middleware(ClusterCors, runtime=runtime)
    return runtime


class ClusterCors:
    def __init__(self, app, runtime):
        self.app, self.runtime = app, runtime

    async def __call__(self, scope, receive, send):
        middleware = CORSMiddleware(self.app,
            allow_origins=[n['public_url'].rstrip('/') for n in self.runtime.nodes.values()],
            allow_methods=['GET', 'HEAD', 'OPTIONS'], allow_headers=['Range'],
            expose_headers=['Content-Length', 'Content-Range', 'Accept-Ranges', 'Content-Disposition'])
        await middleware(scope, receive, send)


def delete_worker_work(jobs, identifier):
    try:
        return jobs.delete_work(identifier)
    except PermissionError as exc:
        raise HTTPException(409, '节点作品被占用或无删除权限，关闭播放器后可重试') from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, '节点暂时无法完成作品删除，请检查节点输出目录和作品库') from exc


def delete_cluster_work(runtime, identifier):
    if identifier.startswith('node:'):
        item = runtime.get_record(identifier)
        if not item:
            raise HTTPException(404, '集群作品不存在')
        runtime._request(item['source_node'], 'POST', '/api/cluster/internal/worker-delete/' + quote(item['source_job_id'], safe=''))
        with runtime.store.connect() as db:
            db.execute('DELETE FROM cluster_catalog WHERE node=? AND id=?', (item['source_node'], item['source_job_id']))
        return {'deleted': True}
    row = runtime.store.get(identifier)
    if not row:
        record = runtime.get_record(identifier)
        origin = record.get('origin_node') if record else None
        if origin and origin != runtime.node_id:
            result = runtime._request(origin, 'POST', '/api/cluster/internal/delete/' + quote(identifier, safe=''))
            with runtime.store.connect() as db:
                db.execute('DELETE FROM cluster_peer_jobs WHERE id=?', (identifier,))
                db.execute('DELETE FROM cluster_catalog WHERE id=?', (identifier,))
            return result
        if delete_worker_work(runtime.jobs, identifier):
            return {'deleted': True}
        raise HTTPException(404, '集群作品不存在')
    if json.loads(row['record'])['status'] != 'done':
        raise HTTPException(409, '生成完成后才能删除作品')
    node = row['node']
    if node == runtime.node_id:
        delete_worker_work(runtime.jobs, identifier)
    else:
        runtime._request(node, 'POST', '/api/cluster/internal/worker-delete/' + quote(identifier, safe=''))
    runtime.store.delete(identifier)
    return {'deleted': True}


def build_view(runtime, path, query):
    if path not in {'/api/status', '/api/preflight', '/api/comfy/control', '/api/jobs', '/api/job-history', '/api/works', '/api/works/page', '/api/videos', '/api/job-stats'}:
        raise HTTPException(400, '集群视图无效')
    all_records = runtime.federated_records()
    records = [j for j in all_records if j.get('_cluster_kind') != 'image']
    identifiers = {j['id'] for j in records}
    if path == '/api/comfy/control':
        ready = any(n.get('online') and n.get('ready') for n in runtime.health.values())
        return {'state': 'ready' if ready else 'waiting_nodes', 'backend_running': ready,
                'restarting': False, 'managed': True, 'manually_stopped': False,
                'message': '集群 GPU 节点就绪' if ready else '等待集群 GPU 节点恢复'}
    if path == '/api/status':
        ready = any(n.get('online') and n.get('ready') for n in runtime.health.values())
        return {'ready': ready, 'cluster': True, 'backend': {'ready': ready, 'message': '集群 GPU 节点就绪' if ready else '等待集群 GPU 节点恢复'},
                'backend_start': {'state': 'ready' if ready else 'waiting_nodes', 'restarting': False},
                'h3_nodes': {'ok': ready, 'missing': [] if ready else ['没有可达的 GPU 节点']},
                'queue': {'queued_count': sum(j['status'] == 'queued' for j in records), 'running_count': sum(j['status'] == 'running' for j in records), 'unlimited_waiting': True},
                'works_count': build_view(runtime, '/api/works', {})['total']}
    if path == '/api/preflight':
        return {'level': 'safe', 'summary': '任务由集群 GPU 节点执行', 'reasons': [], 'actions': [], 'cluster': True}
    if path == '/api/jobs':
        local = [runtime.present(j, runtime.node_id) for j in runtime.jobs.list_active_jobs() if j['id'] not in identifiers]
        return {'items': local + [j for j in records if j['status'] not in FINAL]}
    if path == '/api/job-stats':
        since = float(query.get('since', 0))
        return {'completed': sum(j['status'] == 'done' and (j.get('completed_at') or 0) >= since for j in records)}
    offset, limit = int(query.get('offset', 0)), int(query.get('limit', 100 if path in {'/api/job-history', '/api/videos'} else 24))
    order = query.get('order', 'desc')
    if offset < 0 or not 1 <= limit <= (100 if path == '/api/job-history' else 200) or order not in {'asc', 'desc'}:
        raise ValueError('分页参数无效')
    if path == '/api/job-history':
        local, start = [], 0
        while True:
            page = runtime.jobs.list_job_history(offset=start, limit=100)
            local.extend(runtime.present(j, runtime.node_id) for j in page['items'] if j['id'] not in identifiers)
            if not page.get('has_more'):
                break
            start += 100
        items = local + records
        selected = query.get('status')
        if selected:
            if selected not in FINAL | {'queued', 'running'}:
                raise ValueError('任务状态无效')
            items = [j for j in items if j['status'] == selected]
    else:
        media = query.get('media_type', 'video')
        if media not in {'all', 'image', 'video', 'upscaled'}:
            raise ValueError('作品类型无效')
        image_items = []
        if media in {'all', 'image'}:
            if getattr(runtime, 'image_studio', None) is not None:
                image_items = runtime.image_studio.work_items()
                known = {j.get('image_id') or j['id'] for j in image_items}
                for job in all_records:
                    if job.get('_cluster_kind') == 'image':
                        for image in job.get('images', []):
                            if image['id'] not in known:
                                known.add(image['id'])
                                image_items.append(dict(image, media_type='image', image_id=image['id'], output=image['url'],
                                    resolution=f"{image.get('width', 0)}x{image.get('height', 0)}", mode='图片创作', has_metadata=True))
        items, start = [], 0
        while True:
            page = runtime.jobs.page_works(offset=start, limit=200, image_items=image_items, include_videos=media != 'image', upscaled_only=media == 'upscaled')
            for j in page['items']:
                if j['id'] in identifiers:
                    continue
                if j.get('media_type') == 'image':
                    image_id = j.get('image_id') or j['id']
                    source = j.get('source_node', runtime.node_id)
                    node = runtime.nodes[source]
                    items.append(dict(j, source_node=source, source_name=node.get('name', source),
                                      source_code=node.get('code', source), output=f'/api/image-studio/images/{image_id}/file'))
                else:
                    items.append(runtime.present(j, runtime.node_id))
            if not page['has_more']:
                break
            start += 200
        if media in {'all', 'video'}:
            items.extend(j for j in records if j['status'] == 'done' and j.get('output') and j.get('output_available', True))
            local_ids = {j['id'] for j in items}
            items.extend(j for j in runtime.catalog() if j.get('source_job_id') not in local_ids and j.get('source_job_id') not in identifiers)
        needle = str(query.get('query', '')).strip()[:200].casefold()
        if needle:
            items = [j for j in items if any(needle in str(j.get(k, '')).casefold() for k in ('filename', 'prompt', 'user_brief', 'id'))]
        rating = query.get('rating')
        if rating is not None:
            rating = int(rating)
            if rating not in {-1, 0, 1, 2, 3, 4, 5}:
                raise ValueError('作品评分无效')
            snapshot = runtime.work_ratings.snapshot() if getattr(runtime, 'work_ratings', None) else {}
            items = [j for j in items if (snapshot.get(j.get('filename'), 0) > 0 if rating == -1 else snapshot.get(j.get('filename'), 0) == rating)]
    items.sort(key=lambda j: (j.get('created_at') or 0, j['id']), reverse=order == 'desc')
    if path == '/api/works':
        return {'items': items, 'total': len(items)}
    return {'items': items[offset:offset+limit], 'total': len(items), 'offset': offset, 'limit': limit,
            'next_offset': offset + len(items[offset:offset+limit]), 'has_more': offset + limit < len(items), 'order': order}
