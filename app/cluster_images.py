"""图片复用集群持久队列、执行槽及来源路由；保持原图片接口和密钥隔离。"""
from __future__ import annotations

import base64
import json
import uuid
from dataclasses import asdict

from fastapi import HTTPException, Request

KIND = '_cluster_kind'


def is_image(record):
    return record.get(KIND) == 'image'


def normalize(job):
    return {**job, KIND: 'image', 'media_type': 'image',
            'status': {'completed': 'done', 'failed': 'error'}.get(job['status'], job['status']),
            'updated_at': job.get('updated_at', job.get('finished_at', job.get('created_at', 0)))}


def public_job(record):
    return {**record, 'status': {'done': 'completed', 'error': 'failed'}.get(record['status'], record['status'])}


class ClusterImages:
    def __init__(self, runtime, studio):
        self.runtime, self.studio = runtime, studio

    def create(self, request, principal):
        # 数据 URL 参考与蒙版随队列持久化，工作流仍由执行主机校验和准备。
        payload = {KIND: 'image', 'image_request': request.model_dump(exclude_unset=True),
                   'image_principal': asdict(principal), 'prompt': request.prompt,
                   'total': request.n, 'images': [], 'completed': 0,
                   'model': request.model, 'size': request.size, 'steps': request.steps,
                   'phase': 'queued', 'reference_count': len(request.image) if isinstance(request.image, list) else int(bool(request.image)),
                   'key_id': principal.id if principal.role == 'api' else None}
        record = self.runtime.store.submit(str(uuid.uuid4()), payload)
        return public_job(record)

    def local(self, identifier):
        try:
            return normalize(self.studio.get('jobs', identifier))
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            return None

    def execute(self, identifier, payload):
        from .image_studio import ImageRequest
        from .qwen_keys import QwenPrincipal

        return normalize(self.studio.create(ImageRequest(**payload['image_request']),
            QwenPrincipal(**payload['image_principal']), request_id=identifier, local=True))

    def records(self):
        return [public_job(j) for j in self.runtime.federated_records() if is_image(j)]

    def job(self, identifier, principal):
        from .qwen_keys import assert_visible

        record = self.runtime.get_record(identifier)
        if not record or not is_image(record):
            raise HTTPException(404, '图片任务不存在')
        assert_visible(record, principal)
        return public_job(record)

    def list(self, table, principal):
        items = {j['id']: j for j in self.studio.list(table, limit=10000)}
        for job in self.records():
            rows = job.get('images', []) if table == 'images' else [job]
            for item in rows:
                items[item['id']] = item
        visible = [j for j in items.values() if principal.role != 'api' or j.get('key_id') == principal.id]
        return sorted(visible, key=lambda j: j.get('created_at', 0), reverse=True)[:100]

    def image(self, identifier, principal):
        from .qwen_keys import assert_visible

        try:
            item = self.studio.get('images', identifier)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            item = next((image for job in self.records() for image in job.get('images', [])
                         if image['id'] == identifier), None)
            if item is None:
                raise HTTPException(404, '图片不存在')
        assert_visible(item, principal)
        return item

    def blob(self, node, kind, identifier, index=None):
        if node == self.runtime.node_id:
            path = self.studio.image_path(identifier) if kind == 'image' else self.studio.reference_path(identifier, index)
            return path.read_bytes()
        result = self.runtime._request(node, 'POST', '/api/cluster/internal/image-blob',
            {'kind': kind, 'id': identifier, 'index': index}, timeout=120)
        return base64.b64decode(result['data'], validate=True)

    def cancel_local(self, identifier, metadata=None):
        job = self.local(identifier)
        if job:
            return normalize(self.studio.cancel(identifier))
        # 接收前取消墓碑，不让迟到 execute 重新生成。
        job = {**(metadata or {}), 'id': identifier, 'status': 'canceled', 'phase': 'canceled',
               KIND: 'image', 'images': [], 'created_at': (metadata or {}).get('created_at', 0),
               'total': (metadata or {}).get('total', 0), 'completed': 0}
        self.studio.save('jobs', job)
        return normalize(job)

    def delete(self, identifier, principal):
        job = self.job(identifier, principal)
        if job['status'] in {'queued', 'running'}:
            raise HTTPException(409, '请先取消生成任务')
        origin = job.get('origin_node', self.runtime.node_id)
        if origin != self.runtime.node_id:
            return self.runtime._request(origin, 'POST', '/api/cluster/internal/image-delete-origin/' + identifier)
        node = job.get('source_node')
        if node == self.runtime.node_id:
            self.delete_local(identifier)
        elif node:
            self.runtime._request(node, 'POST', '/api/cluster/internal/image-delete/' + identifier)
        self.runtime.store.delete(identifier)
        return {'deleted': True}

    def delete_local(self, identifier):
        self.studio.delete_job(identifier)
        return {'deleted': True}

    def delete_image(self, identifier, principal):
        item = self.image(identifier, principal)
        node = item.get('source_node', self.runtime.node_id)
        if node == self.runtime.node_id:
            self.studio.delete_image(identifier)
        else:
            self.runtime._request(node, 'POST', '/api/cluster/internal/image-item-delete/' + identifier)
        return {'deleted': True}

    def favorite_local(self, identifier, desired=None):
        from contextlib import closing

        with self.studio._control, closing(self.studio.db()) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT data FROM images WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise HTTPException(404, '图片不存在')
            item = json.loads(row[0])
            item['favorite'] = not item.get('favorite', False) if desired is None else desired
            db.execute('UPDATE images SET data=? WHERE id=?', (json.dumps(item, ensure_ascii=False), identifier))
            db.commit()
            if item.get('job_id'):
                job = self.studio.get('jobs', item['job_id'])
                job['images'] = [item if image['id'] == identifier else image for image in job['images']]
                self.studio._save_control(job)
        return item

    def favorite(self, identifier, principal):
        item = self.image(identifier, principal)
        node = item.get('source_node', self.runtime.node_id)
        return (self.favorite_local(identifier) if node == self.runtime.node_id else
                self.runtime._request(node, 'POST', '/api/cluster/internal/image-favorite/' + identifier,
                                      {'favorite': not item.get('favorite', False)}))


def install(app, runtime, studio):
    images = runtime.images = ClusterImages(runtime, studio)
    studio.cluster = images

    @app.post('/api/cluster/internal/image-blob')
    def blob(request: Request, payload: dict):
        runtime.guard(request)
        if payload.get('kind') not in {'image', 'reference'}:
            raise HTTPException(422, '图片素材类型无效')
        raw = images.blob(runtime.node_id, payload['kind'], payload['id'], payload.get('index'))
        return {'data': base64.b64encode(raw).decode()}

    @app.post('/api/cluster/internal/image-delete/{identifier}')
    def delete(request: Request, identifier: str):
        runtime.guard(request)
        return images.delete_local(identifier)

    @app.post('/api/cluster/internal/image-cancel/{identifier}')
    def cancel(request: Request, identifier: str, payload: dict):
        runtime.guard(request)
        with runtime._create_lock:
            return images.cancel_local(str(uuid.UUID(identifier)), payload.get('record'))

    @app.post('/api/cluster/internal/image-delete-origin/{identifier}')
    def delete_origin(request: Request, identifier: str):
        from .qwen_keys import QwenPrincipal
        runtime.guard(request)
        return images.delete(identifier, QwenPrincipal())

    @app.post('/api/cluster/internal/image-item-delete/{identifier}')
    def delete_image(request: Request, identifier: str):
        runtime.guard(request)
        studio.delete_image(identifier)
        return {'deleted': True}

    @app.post('/api/cluster/internal/image-favorite/{identifier}')
    def favorite(request: Request, identifier: str, payload: dict):
        runtime.guard(request)
        if not isinstance(payload.get('favorite'), bool):
            raise HTTPException(422, '收藏状态必须为布尔值')
        return images.favorite_local(identifier, payload['favorite'])
