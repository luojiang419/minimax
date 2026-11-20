"""集群目录管理；节点编号持久化，镜像副本在首次入网时取得独立身份。"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import socket
import threading
import time
import urllib.request
from urllib.parse import urlsplit

from fastapi import HTTPException, Request


def public_address(value):
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError('服务器地址无效')
    parsed = urlsplit(value.strip())
    if (parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in {'', '/'}):
        raise ValueError('请输入完整的 HTTP/HTTPS 服务器地址')
    try:
        parsed.port
    except ValueError as exc:
        raise ValueError('服务器端口无效') from exc
    return parsed.scheme.lower() + '://' + parsed.netloc.lower()


class ClusterDirectory:
    def __init__(self, runtime):
        self.runtime = runtime
        self.lock = threading.RLock()
        self.last_sync = 0
        config = copy.deepcopy(runtime.config)
        config.setdefault('instance_host', socket.gethostname())
        used = {int(n['sequence']) for n in config['nodes'] if n.get('sequence')}
        next_number = max([0, *used]) + 1
        for node in config['nodes']:
            if not node.get('sequence'):
                node['sequence'] = next_number
                next_number += 1
            node['code'] = f'S{node["sequence"]:03d}'
            node.setdefault('ordinal', node['sequence'])
        config['next_sequence'] = max(next_number, config.get('next_sequence', 1))
        config.setdefault('revision', 1)
        self.apply(config)

    def apply(self, config):
        runtime = self.runtime
        config = copy.deepcopy(config)
        config.update(mode='mesh', role='peer', coordinator_id=config['node_id'])
        config.setdefault('instance_host', socket.gethostname())
        identifiers = [n['id'] for n in config['nodes']]
        if len(identifiers) != len(set(identifiers)) or config['node_id'] not in identifiers or config['coordinator_id'] not in identifiers:
            raise ValueError('集群节点目录无效')
        for node in config['nodes']:
            public_address(node['public_url'])
        with self.lock:
            path = runtime.root / 'config/cluster.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix('.json.new')
            temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
            os.chmod(temporary, 0o600)
            temporary.replace(path)
            runtime.config = config
            runtime.nodes = {n['id']: n for n in config['nodes']}
            runtime.node_id = config['node_id']
            runtime.coordinator = True
            runtime.image_clone = config['instance_host'] != socket.gethostname()
            runtime._selected.clear()

    def snapshot(self):
        with self.lock:
            return {k: copy.deepcopy(v) for k, v in self.runtime.config.items() if k not in {'secret', 'node_id', 'role', 'coordinator_id', 'instance_host'}}

    def adopt_public_identity(self, address):
        runtime = self.runtime
        if not getattr(runtime, 'image_clone', False):
            return
        address = public_address(address)
        if urlsplit(address).hostname in {'localhost', '127.0.0.1', '::1', 'testserver'}:
            return
        with self.lock:
            if not runtime.image_clone:
                return
            if runtime.jobs.list_active_jobs() or any(json.loads(r['record'])['status'] not in {'done', 'error', 'canceled'} for r in runtime.store.rows()):
                raise HTTPException(409, '请先结束镜像中的未完成任务')
            config = copy.deepcopy(runtime.config)
            previous_id = runtime.node_id
            identifier = 'N' + hashlib.sha256(address.encode()).hexdigest()[:16]
            own = next((n for n in config['nodes'] if n['public_url'] == address), None)
            if own is None:
                previous = runtime.nodes[runtime.node_id]
                sequence = config['next_sequence'];config['next_sequence'] += 1
                own = {'id': identifier, 'sequence': sequence, 'ordinal': sequence,
                       'code': f'S{sequence:03d}', 'name': f'S{sequence:03d}', 'public_url': address,
                       'urls': [], 'gpu': bool(previous.get('gpu')), 'slots': previous.get('slots', 1),
                       'enabled': True, 'pending': False, 'updated_at': time.time_ns()}
                config['nodes'].append(own)
            if config.pop('image_standalone', False):
                own.update(sequence=1, ordinal=1, code='S001', name='S001')
                config['nodes'] = [own]
                config['next_sequence'] = 2
            if config.get('queue_node_id') == previous_id:
                config['queue_node_id'] = own['id']
            config.update(node_id=own['id'], instance_host=socket.gethostname(), revision=config['revision'] + 1)
            self.apply(config)

    def rows(self):
        runtime = self.runtime
        if not runtime.coordinator:
            return runtime.rpc('GET', '/api/cluster/internal/servers')
        records = runtime.federated_records()
        rows = []
        for node in runtime.nodes.values():
            if node.get('deleted'):
                continue
            state = runtime.health.get(node['id'], {})
            online = bool(state.get('online') and time.time() - state.get('checked_at', 0) < 30)
            assigned = [j for j in records if j.get('source_node') == node['id']]
            rows.append({'id': node['id'], 'sequence': node['sequence'], 'code': node['code'],
                         'name': node.get('name', node['code']), 'public_url': node['public_url'],
                         'gpu': bool(node.get('gpu')), 'enabled': node.get('enabled', True),
                         'online': online, 'pending': bool(node.get('pending')),
                         'generated_count': state.get('generated_count', sum(j['status'] == 'done' for j in assigned)),
                         'running': sum(j['status'] == 'running' for j in assigned),
                         'queued': sum(j['status'] == 'queued' for j in assigned),
                         'coordinator': node['id'] == runtime.node_id,
                         **({'gpu_workers': state['gpu_workers']} if 'gpu_workers' in state else {})})
        return {'enabled': True, 'items': sorted(rows, key=lambda n: n['sequence'])}

    def change(self, action, payload):
        runtime = self.runtime
        if not runtime.coordinator:
            return runtime.rpc('POST', '/api/cluster/internal/servers', {'action': action, **payload})
        with self.lock:
            config = copy.deepcopy(runtime.config)
            if action == 'add':
                addresses = payload.get('addresses')
                if not isinstance(addresses, list) or not 1 <= len(addresses) <= 100:
                    raise ValueError('每次添加 1–100 个服务器地址')
                addresses = list(dict.fromkeys(public_address(value) for value in addresses))
                by_address = {public_address(n['public_url']): n for n in config['nodes']}
                for address in addresses:
                    if address in by_address:
                        node = by_address[address]
                        if node.get('deleted'):
                            node.update(deleted=False, enabled=True, pending=True,
                                        updated_at=max(time.time_ns(), node.get('updated_at', 0) + 1))
                        continue
                    sequence = config['next_sequence']
                    config['next_sequence'] += 1
                    identifier = 'N' + hashlib.sha256(address.encode()).hexdigest()[:16]
                    code = f'S{sequence:03d}'
                    node = {'id': identifier, 'sequence': sequence, 'ordinal': sequence, 'code': code, 'name': code,
                            'public_url': address, 'urls': [], 'gpu': True, 'slots': 1,
                            'enabled': True, 'pending': True, 'updated_at': time.time_ns()}
                    config['nodes'].append(node)
                    by_address[address] = node
            elif action in {'edit', 'delete'}:
                node = next((n for n in config['nodes'] if n['id'] == payload.get('id') and not n.get('deleted')), None)
                if node is None:
                    raise HTTPException(404, '服务器不存在')
                if action == 'delete':
                    if node['id'] == runtime.node_id:
                        raise HTTPException(409, '当前服务器不能删除')
                    if any(j.get('source_node') == node['id'] and j['status'] not in {'done', 'error', 'canceled'} for j in runtime.federated_records()):
                        raise HTTPException(409, '服务器仍有未结束任务')
                    node.update(deleted=True, enabled=False, pending=False)
                else:
                    name = payload.get('name', node.get('name', node['code']))
                    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60 or any(ord(c) < 32 for c in name):
                        raise ValueError('服务器名称需为 1–60 个字符')
                    address = public_address(payload.get('public_url', node['public_url']))
                    if any(n['id'] != node['id'] and public_address(n['public_url']) == address for n in config['nodes']):
                        raise ValueError('服务器地址已存在')
                    if address != node['public_url']:
                        node.update(public_url=address, urls=[], pending=node['id'] != config['node_id'])
                    node['name'] = name.strip()
                    if 'enabled' in payload:
                        if not isinstance(payload['enabled'], bool):
                            raise ValueError('启用状态无效')
                        node['enabled'] = payload['enabled']
                node['updated_at'] = max(time.time_ns(), node.get('updated_at', 0) + 1)
            else:
                raise ValueError('服务器操作无效')
            config['revision'] += 1
            self.apply(config)
        return self.rows()

    def _raw(self, node, path, payload=None):
        runtime = self.runtime
        data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        request = urllib.request.Request(node['public_url'] + path, data=data,
                                         headers={'X-Minimax-Cluster-Key': runtime.secret, 'Content-Type': 'application/json'})
        with runtime._opener.open(request, timeout=5) as response:
            return json.load(response)

    def provision(self, identifier):
        runtime = self.runtime
        node = runtime.nodes.get(identifier)
        if not node or node.get('deleted') or not node.get('pending'):
            return
        identity = self._raw(node, '/api/cluster/internal/health')
        if identity.get('protocol') != 1 or identity.get('active_ids'):
            raise ValueError('服务器不兼容或有运行任务')
        # 镜像继承 B 的身份时，第一次入网原子地替换为独立且不复用的序号。
        payload = {'node_id': identifier, 'directory': self.snapshot()}
        result = self._raw(node, '/api/cluster/internal/enroll', payload)
        if result.get('node_id') != identifier:
            raise ValueError('服务器编号校验失败')
        with self.lock:
            config = copy.deepcopy(runtime.config)
            for entry in config['nodes']:
                if entry['id'] == identifier and entry['public_url'] == node['public_url']:
                    entry['pending'] = False
            self.apply(config)

    def enroll(self, payload):
        runtime = self.runtime
        if runtime.jobs.list_active_jobs():
            raise HTTPException(409, '服务器仍有运行任务')
        directory = payload.get('directory')
        identifier = payload.get('node_id')
        if not isinstance(directory, dict) or identifier not in {n['id'] for n in directory.get('nodes', [])}:
            raise ValueError('集群目录无效')
        if identifier != runtime.node_id and any(json.loads(r['record'])['status'] not in {'done', 'error', 'canceled'} for r in runtime.store.rows()):
            raise HTTPException(409, '服务器仍有未结束任务')
        config = {**directory, 'secret': runtime.secret, 'node_id': identifier, 'role': 'peer'}
        self.apply(config)
        return {'node_id': runtime.node_id}

    def merge(self, directory):
        if not isinstance(directory, dict):
            raise ValueError('集群目录无效')
        with self.lock:
            config = copy.deepcopy(self.runtime.config)
            nodes = {n['id']: n for n in config['nodes']}
            for incoming in directory.get('nodes', []):
                public_address(incoming['public_url'])
                previous = nodes.get(incoming['id'])
                if previous is None or incoming.get('updated_at', 0) > previous.get('updated_at', 0):
                    nodes[incoming['id']] = copy.deepcopy(incoming)
                elif incoming.get('updated_at', 0) == previous.get('updated_at', 0) and not incoming.get('pending', False):
                    previous['pending'] = False
            # 并行入网时，同号按稳定节点 ID 仲裁，另一个自动顺延；媒体永远绑定不变的 ID。
            used = set()
            next_number = max([config.get('next_sequence', 1), directory.get('next_sequence', 1), *[n.get('sequence', 0) + 1 for n in nodes.values()]])
            ordered = sorted(nodes.values(), key=lambda n: (n.get('ordinal', n.get('sequence', 0)), n['id']))
            for node in ordered:
                previous_code = node.get('code')
                node.setdefault('ordinal', node.get('sequence', 1))
                number = max(1, node['ordinal'])
                while number in used:
                    number += 1
                node['sequence'] = number
                next_number = max(next_number, number + 1)
                used.add(node['sequence'])
                node['code'] = f'S{node["sequence"]:03d}'
                if node.get('name') == previous_code:
                    node['name'] = node['code']
                if node['id'] == self.runtime.node_id:
                    node['pending'] = False
            before = json.dumps(config['nodes'], sort_keys=True)
            config['nodes'] = sorted(nodes.values(), key=lambda n: (n['sequence'], n['id']))
            if before != json.dumps(config['nodes'], sort_keys=True):
                config['next_sequence'] = max(next_number, config.get('next_sequence', 1))
                config['revision'] += 1
                config['role'] = 'peer'
                self.apply(config)


def install_management(app, runtime):
    directory = ClusterDirectory(runtime)
    runtime.directory = directory

    def access(request):
        from .qwen_keys import check_management_request
        check_management_request(request)
        marker = runtime.root / 'config/public-release.json'
        if marker.exists() and json.loads(marker.read_text()).get('edition') == 'video-clone':
            from .public_settings import is_owner
            if not is_owner(request, runtime.root):
                raise HTTPException(401, '请先解锁设置')

    @app.get('/api/cluster/servers')
    def servers(request: Request):
        access(request)
        return directory.rows()

    @app.post('/api/cluster/servers')
    def change(request: Request, payload: dict):
        access(request)
        try:
            return directory.change(payload.get('action'), payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get('/api/cluster/internal/servers')
    def internal_servers(request: Request):
        runtime.guard(request)
        return directory.rows()

    @app.post('/api/cluster/internal/servers')
    def internal_change(request: Request, payload: dict):
        runtime.guard(request)
        if not runtime.coordinator:
            raise HTTPException(409, '当前节点不是调度服务器')
        try:
            return directory.change(payload.get('action'), payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get('/api/cluster/internal/directory')
    def snapshot(request: Request):
        runtime.guard(request)
        return directory.snapshot()

    @app.post('/api/cluster/internal/merge')
    def merge(request: Request, payload: dict):
        runtime.guard(request)
        try:
            directory.merge(payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {'merged': True}

    @app.post('/api/cluster/internal/enroll')
    def enroll(request: Request, payload: dict):
        runtime.guard(request)
        try:
            return directory.enroll(payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    return directory
