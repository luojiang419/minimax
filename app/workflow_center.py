"""持久化工作流、跨目录资源引用及可恢复下载；不加载 GPU 权重。"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from . import adult_video_access
from .external_models import ROOT, atomic_json, identify, load_settings, walk_weights
from .process_lock import InterProcessLock

FAMILIES = {'MiniMaxImage': 'minimax-image', 'Qwen2.1': 'qwen21', 'Krea2': 'krea2', 'H3': 'h3', 'ZImage': 'zimage', 'MOSS': 'moss'}
FIELDS = {'main': 'model', 'base': 'base_model', 'encoder': 'clip', 'vae': 'vae', 'audio': 'audio_vae', 'style': 'style'}
ACTIVE_DOWNLOADS = {'queued', 'downloading', 'verifying'}


def read(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return copy.deepcopy(default)


class Center:
    def __init__(self, root=ROOT, *, model_root=None):
        self.root = Path(root)
        if model_root is None:
            from .config import COMFY_DIR
            model_root = COMFY_DIR / 'models'
        self.model_root = Path(model_root)
        self.file = self.root / 'config/workflow-center.json'
        self.runtime = self.root / 'outputs/runtime/model-downloads'

    def policy(self):
        return read(self.root / 'config/workflow-policy.json', {})

    def allowed(self, workflow):
        policy = self.policy()
        return (not policy.get('allowed_families') or workflow.get('family') in policy['allowed_families']) and not any(
            word.lower() in str(workflow.get('name', '')).lower() for word in policy.get('excluded_names', []))

    def visible_defaults(self, data, workflows):
        ids = {w['id'] for w in workflows}
        return {kind: id if id in ids else '' for kind, id in data['defaults'].items()}

    def saved_workflows(self, data, catalog=None):
        catalog = self.catalog() if catalog is None else catalog
        return [{**w, **data.get('workflow_overrides', {}).get(w['id'], {})}
                for w in catalog['presets']] + copy.deepcopy(data['workflows'])

    def require_video_access(self, id):
        if not isinstance(id, str) or not id or id == '__legacy__' or adult_video_access.unlocked():
            return
        if id in adult_video_access.WORKFLOW_IDS:
            raise ValueError(adult_video_access.LOCKED_MESSAGE)
        data = self.load()
        saved = data.get('workflow_overrides', {}).get(id) or next((w for w in data['workflows'] if w['id'] == id), None)
        if saved and restricted_workflow(saved, data['resources']):
            raise ValueError(adult_video_access.LOCKED_MESSAGE)

    def check_family(self, family):
        if not self.allowed({'family': family}):
            raise ValueError('此节点未开放该模型架构，请选择节点提供的可用工作流')

    def catalog(self):
        data = read(self.root / 'scripts/workflow-model-catalog.json', {'resources': [], 'presets': []})
        # 默认 Qwen 使用本机现有配置，不将另一精度伪装为已安装。
        from .qwen_node_profile import MODEL, CLIP
        VAE = 'qwen_image_2.1_vae_bf16.safetensors'
        for id, name in [('qwen', MODEL), ('qwen-enc', CLIP), ('qwen-vae', VAE)]:
            item = next((r for r in data['resources'] if r['id'] == id), None)
            if item:
                item['filename'] = name
                manifest = read(self.root / 'scripts/qwen21-models.json', {'models': {}})['models']
                entry = manifest.get(item['category_dir'] + '/' + name, {})
                item.update(entry)
                item['bytes'] = entry.get('size')
                if entry.get('urls') or entry.get('parts'):
                    item['source'] = '魔搭'
        from .workflow_dependencies import MANIFEST, resource
        if (self.root / MANIFEST).is_file():
            runtime = resource(self.root)
            data['resources'].append(runtime)
            for item in data['resources']:
                if item['id'] != runtime['id'] and item.get('category') == '节点依赖':
                    item.update({key: value for key, value in runtime.items() if key not in {'id', 'name'}})
        if (self.root/'scripts/moss-dependencies.json').is_file():
            from .moss_dependencies import resource as moss_resource
            runtime = moss_resource(self.root)
            data['resources'] = [item for item in data['resources'] if item['id'] != runtime['id']] + [runtime]
        from .workflow_labels import localize_catalog
        return localize_catalog(data)

    def load(self):
        data = read(self.file, {'schema': 1, 'resources': {}, 'workflows': [],
                                'defaults': {'图片': '', '视频': ''},
                                'settings': {'directory': '', 'network': 'auto', 'proxy': '', 'auto_scan': True}})
        if not data['settings'].get('routing_version') and data['settings'].get('network') == 'direct':
            data['settings']['network'] = 'auto'
        return data

    def change(self, action):
        with InterProcessLock(self.file.with_suffix('.lock'), 30):
            data = self.load()
            result = action(data)
            atomic_json(self.file, data)
            return result

    def resources(self, data=None, *, catalog=None, overview=False, only=None, checks=None):
        data = self.load() if data is None else data
        catalog = self.catalog() if catalog is None else catalog
        checks = {} if checks is None else checks
        items = {r['id']: r for r in catalog['resources']}
        for id, local in data['resources'].items():
            catalog_item = items.get(id, {})
            items[id] = {**catalog_item, **local, 'id': id}
            if (catalog_item.get('parts') and 'parts' not in local
                    and (local.get('sha256', catalog_item.get('sha256')) != catalog_item.get('sha256')
                         or local.get('bytes', catalog_item.get('bytes')) != catalog_item.get('bytes'))):
                items[id].pop('parts', None)
            # 升级来源时保留用户路径；相同内容的旧注册记录不能遮住新增国内源。
            if (catalog_item.get('urls') and catalog_item.get('sha256')
                    and local.get('sha256', catalog_item['sha256']) == catalog_item['sha256']
                    and local.get('bytes', catalog_item.get('bytes')) == catalog_item.get('bytes')
                    and not catalog_item.get('parts') and not local.get('parts')):
                items[id]['urls'] = list(dict.fromkeys([*catalog_item['urls'], *local.get('urls', [])]))
                if local.get('sha256') == catalog_item['sha256'] and local.get('bytes') == catalog_item.get('bytes'):
                    items[id]['blocked'] = bool(catalog_item.get('blocked'))
            if (catalog_item.get('parts') and local.get('sha256') == catalog_item.get('sha256')
                    and local.get('bytes') == catalog_item.get('bytes')):
                items[id]['parts'] = catalog_item['parts']
                items[id]['blocked'] = bool(catalog_item.get('blocked'))
            if catalog_item.get('files') and local.get('files'):
                merged = dict(local['files'])
                for name, spec in catalog_item['files'].items():
                    saved = merged.get(name, {})
                    if saved.get('sha256') == spec.get('sha256') and saved.get('size') == spec.get('size'):
                        merged[name] = {**saved, 'urls': list(dict.fromkeys([*spec.get('urls', []), *saved.get('urls', [])]))}
                items[id]['files'] = merged
        if not adult_video_access.unlocked():
            items = {id: item for id, item in items.items() if not adult_video_access.restricted_resource(id, item)}
        if only is not None:
            ids = set(only)
            dependencies = {items[id].get('recovery_id') for id in ids if id in items}
            items = {id: item for id, item in items.items() if id in ids or id in dependencies}
        for item in items.values():
            item.pop('availability_error', None)
            try:
                item.setdefault('path', '')
                if not item['path'] and item.get('filename') and item.get('bytes'):
                    match = next((local for local in data['resources'].values()
                                  if local.get('filename') in [item['filename'], *item.get('aliases', [])]
                                  and local.get('bytes') == item.get('bytes') and not local.get('detached')
                                  and local.get('path') and Path(local['path']).is_file()), None)
                    if match:
                        item['path'] = match['path']
                if item.get('bundled'):
                    from .workflow_prompt_resources import DIRECTORY
                    item['path'] = str(self.root / DIRECTORY / item['filename'])
                if not item['path'] and item.get('filename'):
                    candidate = self.model_root / item['category_dir'] / item['filename']
                    if candidate.is_file() and not item.get('detached'):
                        item['path'] = str(candidate)
                path = Path(item['path']) if item['path'] else None
                ready = bool(path and path.is_file() and not item.get('detached'))
                if item.get('kind') == 'directory':
                    ready = bool(path and path.is_dir() and not item.get('detached') and
                                 all((path / name).is_file() for name in item.get('required_files', [])) and
                                 all((path / name).is_file() and (path / name).stat().st_size == spec['size']
                                     for name, spec in item.get('files', {}).items()))
                if item.get('kind') == 'workflow-runtime':
                    if 'extensions_ready' not in checks:
                        from .workflow_runtime import available
                        if overview:
                            checks['extensions'] = self.extension_profile(overview=True)
                            checks['extensions_ready'] = bool(checks['extensions'])
                        else:
                            checks['extensions_ready'] = available(self.root)
                    ready = checks['extensions_ready']
                if item.get('kind') == 'moss-runtime':
                    from .moss_runtime import available
                    ready = available(self.root, verify_integrity=False) if overview else available(self.root)
                if item.get('kind') == 'bundled-wildcards':
                    folder = self.root/'app/workflow_resources/wildcards'
                    groups = read(folder/'groups.json', {})
                    manifest = read(folder/'manifest.json', {})
                    ready = bool(groups.get(item['id'], {}).get('files')) and all((folder/name).is_file() and hashlib.sha256((folder/name).read_bytes()).hexdigest() == manifest.get(name)
                        for name in groups.get(item['id'], {}).get('files', []))
                    item['path'] = str(folder)
                if ready and item.get('bytes') and item.get('kind') not in {'directory', 'workflow-runtime', 'moss-runtime', 'bundled-wildcards'}:
                    ready = path.stat().st_size == item['bytes']
                if ready and item.get('bundled'):
                    ready = hashlib.sha256(path.read_bytes()).hexdigest() == item['sha256']
                item['ready'] = ready
                item['can_relink'] = bool(not ready and path and path.is_file())
            except OSError as error:
                ready = False
                item.update(ready=False, can_relink=False, availability_error=str(error))
            item['download_id'] = 'workflow-runtime' if item.get('kind') == 'workflow-runtime' else item['id']
            task = self.download_task(item['download_id']) or self.download_task(item['id'])
            item['task'] = task
            item['state'] = ('已下载（外部引用）' if item.get('external') else '已下载') if ready else {
                'queued': '排队中', 'downloading': '下载中', 'verifying': '校验中', 'paused': '已暂停',
                'failed': '下载失败', 'interrupted': '已中断'}.get(task.get('state'), '未引用' if item.get('detached') else '未下载')
            item['downloadable'] = bool(((item.get('urls') or item.get('parts')) and item.get('sha256') or item.get('files')) and item.get('bytes') and not item.get('blocked'))
            if not item['downloadable']:
                if item.get('external'):
                    item['download_reason'] = '仅有本地引用，请定位模型文件后重新导入。'
                else:
                    item['download_reason'] = item.get('note') or '下载地址或校验信息待核实，请导入已取得的文件。'
            if item.get('availability_error'):
                item['state'] = '读取失败'
        self.apply_recovery_sources(items)
        return items if only is None else {id: items[id] for id in only if id in items}

    @staticmethod
    def apply_recovery_sources(items):
        for item in items.values():
            source_id = item.get('recovery_id')
            source = items.get(source_id)
            if (not item.get('external') or item.get('detached') or item['ready'] or item['downloadable']
                    or not source or source.get('external') or source_id.startswith('local-')
                    or source.get('blocked') or source.get('detached') or source.get('kind')
                    or not (source['ready'] or source['downloadable'])
                    or not re.fullmatch('[0-9a-f]{64}', str(item.get('sha256', '')))
                    or any(item.get(key) != source.get(key) for key in ('filename', 'bytes', 'sha256'))):
                continue
            # 保留旧资源 ID 和原始路径。下载、分片、位置和状态沿用同一目录资源。
            item['original_path'] = item['path']
            for key in ('path', 'category_dir', 'directory', 'task', 'state', 'ready', 'download_id', 'downloadable', 'source'):
                item[key] = source.get(key)
            item['recovered_from'] = source_id
            item['note'] = '使用已核实的同一文件，下载与公开资源共用进度。'
            item.pop('download_reason', None)

    def workflows(self, data=None, resources=None, *, catalog=None):
        data = self.load() if data is None else data
        catalog = self.catalog() if catalog is None else catalog
        resources = self.resources(data, catalog=catalog) if resources is None else resources
        workflows = self.saved_workflows(data, catalog)
        if not adult_video_access.unlocked():
            workflows = [w for w in workflows if not restricted_workflow(w, data['resources'])]
        workflows = [w for w in workflows if self.allowed(w)]
        for w in workflows:
            if w.get('recipe'):
                from .workflow_recipes import specification
                spec = specification(w['recipe'])
                # 旧版保存的工作流沿用配方的最新双分支能力，无需重新创建。
                w['min_references'] = spec['min_references']
                w['max_references'] = spec['max_references']
            from .workflow_prompt_resources import profile, skill_id
            w['prompt_skill'] = skill_id(w, resources.get(w.get('main')))
            try:
                w['prompt_profile'] = profile(w, self.root)
            except ValueError as error:
                w['prompt_profile'] = {'id': w['prompt_skill'], 'error': str(error)}
            if w.get('recipe') and 'workflow-runtime' in resources:
                w['dependencies'] = list(dict.fromkeys([*w.get('dependencies', []), 'workflow-runtime']))
            ids = references(w)
            w['missing'] = [id for id in ids if not resources.get(id, {}).get('ready')]
            w['ready'] = not w['missing'] and w.get('supported', False)
            if (w.get('prompt_profile') or {}).get('error'):
                w['ready'] = False
            if w.get('recipe'):
                from .workflow_runtime import available
                w['runtime_ready'] = resources['workflow-runtime']['ready'] if 'workflow-runtime' in resources else available(self.root)
                w['ready'] = w['ready'] and w['runtime_ready']
            w['default'] = w['id'] in data['defaults'].values()
        return [w for w in workflows if w['ready']] if self.policy().get('ready_only') else workflows

    def extension_profile(self, *, overview):
        from .workflow_runtime import profile
        try:
            return profile(self.root, verify_integrity=False) if overview else profile(self.root)
        except (OSError, ValueError, TypeError):
            return None

    def state(self, *, overview=False):
        data = self.load()
        if not data.get('legacy_imported'):
            # 升级后保留既有外部模型选择，并将实际文件加入新组合下拉。
            warnings = []
            for family, settings in load_settings(self.root).items():
                display_family = next((name for name, code in FAMILIES.items() if code == family), None)
                entries = [(path, role) for role, path in settings.get('components', {}).items() if path]
                entries += [(item['path'], 'lora') for item in settings.get('loras', []) if item.get('path')]
                if settings.get('path') and Path(settings['path']).is_file():
                    entries.append((settings['path'], None))
                for path, role in entries:
                    result = self.register(path, display_family, role)
                    warnings.extend(result['warnings'])
            self.change(lambda current: current.update(legacy_imported=True, migration_warnings=warnings))
            data = self.load()
        catalog, checks = self.catalog(), {}
        resources = self.resources(data, catalog=catalog, overview=overview, checks=checks)
        if 'extensions' not in checks and (checks.get('extensions_ready') or (self.root / 'config/workflow-extensions.json').is_file()):
            checks['extensions'] = self.extension_profile(overview=overview)
        extensions = str(Path(checks['extensions']['custom_nodes']).parent) if checks.get('extensions') else ''
        workflows = self.workflows(data, resources, catalog=catalog)
        return {'resources': list(resources.values()), 'workflows': workflows,
                'defaults': self.visible_defaults(data, workflows), 'settings': data['settings'], 'model_root': str(self.model_root),
                **({'allowed_families': self.policy()['allowed_families']} if self.policy().get('allowed_families') else {}),
                'migration_warnings': data.get('migration_warnings', []), 'extensions_directory': extensions}

    def choices(self):
        data = self.load()
        workflows = self.workflows(data)
        from .h3_auto_acceleration import ensure_policy, public_policy
        return {**({'allowed_families': self.policy()['allowed_families']} if self.policy().get('allowed_families') else {}),
                'hardware_acceleration': public_policy(ensure_policy(self.root)),
                'defaults': self.visible_defaults(data, workflows), 'workflows': [{k: w.get(k) for k in
            ('id', 'name', 'description', 'family', 'type', 'ready', 'steps', 'cfg', 'supported', 'route', 'recipe', 'runtime_ready', 'min_references', 'max_references', 'prompt_skill', 'prompt_profile')} for w in workflows]}

    def register(self, value, family=None, role=None):
        catalog = self.resources(overview=True)
        known = {r.get('filename', '').lower(): r for r in catalog.values() if r.get('filename')}
        paths = walk_weights(str(value), []) if Path(value).is_dir() else [Path(value).expanduser().resolve()]
        if Path(value).is_dir():
            for item in catalog.values():
                if item.get('kind') == 'directory':
                    for folder in Path(value).rglob(item['filename']):
                        if folder.is_dir():
                            self.change(lambda data, r=item, p=folder: data['resources'].__setitem__(r['id'],
                                {'path': str(p.resolve()), 'external': True, 'managed': False, 'detached': False}))
            for current, dirs, files in os.walk(Path(value), followlinks=False):
                dirs[:] = [name for name in dirs if not (Path(current) / name).is_symlink()
                           and not getattr(Path(current) / name, 'is_junction', lambda: False)()]
                paths.extend(Path(current) / name for name in files if name.lower() in known and Path(name).suffix.lower() not in {'.safetensors', '.gguf'})
        imported, warnings = [], []
        unlocked = adult_video_access.unlocked()
        for path in paths:
            if not unlocked and adult_video_access.restricted_model(path):
                continue
            if path.suffix.lower() not in {'.safetensors', '.gguf'} and path.name.lower() not in known:
                continue
            try:
                matches = {name: identify(path, code) for name, code in FAMILIES.items()} if path.suffix.lower() in {'.safetensors', '.gguf'} else {}
                candidates = [r for r in catalog.values() if r.get('filename', '').lower() == path.name.lower()]
                same_path = next((r for r in candidates if r.get('path') and os.path.normcase(str(Path(r['path']).resolve())) == os.path.normcase(str(path.resolve()))), None)
                match = same_path or next((r for r in candidates if not r['id'].startswith('local-')), None) or known.get(path.name.lower())
                size = path.stat().st_size
                if match and match.get('bytes') and match['bytes'] != size:
                    # 文件头已验证完整；同名不同版本保留为独立的本地资源。
                    match = None
                detected = family or (match or {}).get('family') or next((f for f, roles in matches.items() if roles and roles != ['lora']), '待指定')
                roles = matches.get(detected, [])
                if role == 'base_model':
                    detected = 'ZImageBase'; roles = matches.get('ZImage', [])
                if family and role and ('model' if role == 'base_model' else role) not in roles and not (role == 'lora' and 'turbo' in roles):
                    raise ValueError('模型与此组件位置不兼容')
                category = (match or {}).get('category') if (match or {}).get('category') != '待识别' else None
                category = category or {'model': '视频主模型' if detected == 'H3' else '图片主模型', 'base_model': '图片主模型',
                    'ref_model': '视频主模型', 'clip': '文本编码器', 'vae': 'VAE', 'audio_vae': '音频 VAE',
                    'lora': 'LoRA', 'turbo': 'LoRA', 'style': 'LoRA'}.get(role or next(iter(roles), ''), '待识别')
                id = (match or {}).get('id')
                if not id or (not same_path and match.get('path')):
                    id = 'local-' + hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()[:20]
                item = {**{key: match[key] for key in ('urls', 'parts', 'sha256', 'network', 'route', 'note', 'source_url', 'blocked') if match and key in match},
                        'id': id, 'name': (match or {}).get('name', path.stem), 'filename': path.name, 'path': str(path),
                        'family': detected, 'category': category, 'category_dir': (match or {}).get('category_dir', 'resources'),
                        'version': (match or {}).get('version', '本地导入'), 'bytes': size,
                        'external': True, 'managed': False, 'detached': False, 'source': (match or {}).get('source', '本地文件')}
                imported.append(item)
            except (ValueError, OSError, TypeError, KeyError) as error:
                warnings.append(f'{path.name}：{error}')
        def save(data):
            for item in imported:
                previous = data['resources'].get(item['id'], {})
                if previous.get('managed') and previous.get('path') == item['path']:
                    item.update(managed=True, external=False)
                data['resources'][item['id']] = {**previous, **item}
        self.change(save)
        return {'ids': [r['id'] for r in imported], 'warnings': warnings}

    def relink(self, id, value):
        previous = self.load()['resources'].get(id)
        if not previous or not previous.get('external') or not id.startswith('local-'):
            raise ValueError('这条记录不是可重定位的自定义模型引用')
        path = Path(value).expanduser().resolve()
        if path.name.casefold() != previous.get('filename', '').casefold() or not path.is_file():
            raise ValueError('请选择与原记录同名的模型文件')
        stat = path.stat()
        if previous.get('bytes') != stat.st_size:
            raise ValueError('文件大小与原记录不一致，请核对模型版本')
        from .external_models import _header
        _header(str(path), stat.st_size, stat.st_mtime_ns)
        if previous.get('sha256'):
            from .clone_depth_runtime import matches
            if not matches(path, {'size': stat.st_size, 'sha256': previous['sha256']}, verify_hash=True):
                raise ValueError('SHA-256 与原记录不符，请选择同版本文件')
        family = FAMILIES.get(previous.get('family'))
        if family and not identify(path, family):
            raise ValueError('模型文件与原记录的架构不符')

        def save(data):
            if data['resources'].get(id) != previous:
                raise ValueError('模型引用已更新，请刷新后重试')
            data['resources'][id].update(path=str(path), detached=False)
        self.change(save)

    def save_workflow(self, value, *, update=False):
        if not isinstance(value, dict) or value.get('family') not in FAMILIES:
            raise ValueError('请选择支持的生成模型架构')
        name = str(value.get('name', '')).strip()
        if not self.allowed(value):
            raise ValueError('此节点未开放该工作流，请选择节点提供的可用工作流')
        if not 1 <= len(name) <= 80:
            raise ValueError('工作流名称须为 1～80 字')
        family = value['family']
        if not adult_video_access.unlocked() and restricted_workflow(value, self.load()['resources']):
            raise ValueError(adult_video_access.LOCKED_MESSAGE)
        existing = next((w for w in self.workflows() if w['id'] == value.get('id')), None) if update else None
        if update and existing is None:
            raise ValueError('工作流不存在，请刷新后重试')
        if existing and existing.get('supported') is False:
            raise ValueError('此后处理工作流尚未接入编辑器')
        w = {key: copy.deepcopy(value[key]) for key in [*FIELDS, 'loras', 'route', 'prompt_skill', 'companion_resources', 'director'] if key in value}
        if w.get('director'):
            if family != 'H3' or w['director'] != 'slop':
                raise ValueError('Director 与工作流架构不兼容')
            w['dependencies'] = ['moss-runtime']
        if value.get('recipe'):
            from .workflow_recipes import specification
            spec = specification(value['recipe'])
            if family != spec['family']:
                raise ValueError('多阶段工作流模板与所选模型架构不兼容')
            w.update(recipe=value['recipe'], dependencies=[spec['upscale'][1]] + (['florence-promptgen'] if value['recipe'] == 'zit-i2i' else []),
                     min_references=spec['min_references'], max_references=spec['max_references'])
            w['dependencies'] += [resource_id for _, resource_id in spec.get('extra_upscales', [])]
            w['dependencies'] += spec.get('dependencies', [])
        w.update(id='custom-' + uuid.uuid4().hex, name=name, family=family,
                 type='视频' if family == 'H3' else '图片', builtin=False, supported=True,
                 steps=int(value.get('steps', 20)), cfg=float(value.get('cfg', 1)), description=str(value.get('description', ''))[:500])
        if not 1 <= w['steps'] <= 80 or not math.isfinite(w['cfg']) or not 0 <= w['cfg'] <= 30:
            raise ValueError('采样步数或 CFG 超出范围')
        if family == 'MiniMaxImage' and (w['steps'] != 6 or w['cfg'] != 1):
            raise ValueError('MiniMax Image 固定6步、CFG 1')
        if family == 'H3' and w['steps'] < 4:
            raise ValueError('H3 采样步数须不少于 4')
        if w.get('recipe') and w['steps'] < 4:
            raise ValueError('多阶段工作流的采样步数须不少于 4')
        if family == 'H3' and w['cfg'] != 1:
            raise ValueError('H3 基础引导器的 CFG 固定为 1')
        from .workflow_recipes import normalize_advanced
        advanced = normalize_advanced(value.get('advanced', {}), family=family, recipe=w.get('recipe'),
                                      default_h3=bool(existing and existing['id'] == 'h3-default'), steps=w['steps'])
        if advanced:
            w['advanced'] = advanced
        if value.get('supported') is False:
            w['description'] = '基础生成组件组合；不包含原预设中的多阶段修复、放大或补帧节点'
        resources = self.resources()
        if family == 'MOSS':
            w['dependencies'] = list(dict.fromkeys([*w.get('dependencies', []), 'moss-runtime']))
            if not w.get('prompt_skill'):
                raise ValueError('MOSS 工作流必须绑定 MOSS 配套提示词技巧')
        from .workflow_prompt_resources import profile
        profile(w, self.root)
        required = ['main', 'encoder', 'vae'] + (['audio'] if family == 'H3' else [])
        if any(not w.get(key) for key in required):
            raise ValueError('请为所有必需组件选择模型；缺失文件可以保存为草稿')
        if w.get('recipe') == 'zib-zit' and not w.get('base'):
            raise ValueError('双阶段工作流必须选择独立的 Base 主模型')
        if len(w.get('loras', [])) > 32:
            raise ValueError('最多组合 32 个 LoRA')
        for lora in w.get('loras', []):
            strength = float(lora.get('strength', 1))
            if not math.isfinite(strength) or not -2 <= strength <= 2:
                raise ValueError('LoRA 强度须为 -2～2')
            lora['strength'] = strength
        for key, role in FIELDS.items():
            if w.get(key):
                self.check_component(resources.get(w[key]), family, role, w.get('route'))
        for lora in w.get('loras', []):
            self.check_component(resources.get(lora['id']), family, 'lora', w.get('route'))
        if existing:
            w.update(id=existing['id'], builtin=existing.get('builtin', False))
            def save(data):
                if w['builtin']:
                    data.setdefault('workflow_overrides', {})[w['id']] = w
                else:
                    data['workflows'] = [w if item['id'] == w['id'] else item for item in data['workflows']]
            self.change(save)
        else:
            self.change(lambda data: data['workflows'].append(w))
        return w

    def check_component(self, item, family, role, route=None):
        if not item or item.get('family') != ('ZImageBase' if role == 'base_model' else family):
            raise ValueError('组件架构与工作流不兼容')
        category = {'model': ['图片主模型', '视频主模型'], 'base_model': ['图片主模型'], 'clip': ['文本编码器'], 'vae': ['VAE'],
                    'audio_vae': ['音频 VAE'], 'style': ['LoRA'], 'lora': ['LoRA']}[role]
        if item.get('category') not in category:
            raise ValueError('组件类别不匹配')
        if family == 'H3' and route and item.get('route') and item['route'] != route:
            raise ValueError('H3 FL2VA / REF2VA 组件不能混用')
        if item.get('ready'):
            if item.get('recovered_from'):
                from .workflow_dependencies import _hash_file
                path = Path(item['path'])
                stat = path.stat()
                if _hash_file(str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != item['sha256']:
                    raise ValueError('恢复文件 SHA-256 与原记录不符：' + item['filename'])
            roles = identify(Path(item['path']), FAMILIES[family])
            if role == 'base_model':
                role = 'model'
            if role == 'model' and route == 'REF2VA':
                role = 'ref_model'
            if role not in roles and not (role == 'lora' and 'turbo' in roles):
                raise ValueError('文件头与所选组件不兼容：' + item['filename'])

    def resolve(self, id, kind, *, mode=None, prepare_missing=False):
        data = self.load()
        explicit = bool(id)
        if id == '__legacy__':
            return None
        id = id or data['defaults'].get(kind)
        if not id:
            return None
        catalog = self.catalog()
        if kind == '视频' and not adult_video_access.unlocked():
            saved = next((w for w in self.saved_workflows(data, catalog) if w['id'] == id), {'id': id})
            if restricted_workflow(saved, data['resources']):
                if explicit:
                    raise ValueError(adult_video_access.LOCKED_MESSAGE)
                return None
        resources = self.resources(data, catalog=catalog)
        w = next((w for w in self.workflows(data, resources, catalog=catalog) if w['id'] == id), None)
        if w is None and prepare_missing and id == 'h3-ref-turbo4-flow':
            w = next((w for w in self.catalog()['presets'] if w['id'] == id and self.allowed(w)), None)
            if w:
                w = copy.deepcopy(w)
                w['missing'] = [key for key in references(w) if not resources.get(key, {}).get('ready')]
        if not w and not explicit and self.policy():
            return None
        if not w or w['type'] != kind or not w.get('supported'):
            raise ValueError('工作流不存在、类型不符或尚未适配')
        if kind == '视频' and mode and mode != 'references' and w.get('route') == 'REF2VA':
            raise ValueError('REF2VA 工作流仅适用于参考素材模式')
        preparing = prepare_missing and kind in {'图片', '视频'}
        # Krea 多阶段参考图还需官方 Style LoRA，纳入同一资源快照自动准备。
        if preparing and mode == 'references' and w.get('recipe') in {'krea', 'krea-v5'} and not w.get('style'):
            w = copy.deepcopy(w)
            w['style'] = 'krea-style'
            w['missing'] = [key for key in references(w) if not resources.get(key, {}).get('ready')]
        from .workflow_prompt_resources import profile
        prompt_profile = profile(w, self.root)
        missing = list(w['missing'])
        if missing and not preparing:
            raise ValueError('工作流资源缺失，请先补齐：' + '、'.join(resources.get(i, {}).get('name', i) for i in w['missing']))
        pending = {}
        if missing:
            for key in missing:
                item = resources.get(key)
                if not item or not item.get('downloadable'):
                    raise ValueError('工作流资源没有已核实的下载来源，请导入已有文件：' + (item or {}).get('name', key))
            for key in missing:
                item = resources[key] = copy.deepcopy(resources[key])
                path = item['path'] if item.get('kind') in {'workflow-runtime', 'moss-runtime'} else str(self.download_target(item))
                item['path'] = path
                roles = [role for field, role in FIELDS.items() if w.get(field) == key]
                if any(l['id'] == key and l.get('enabled', True) for l in w.get('loras', [])):
                    roles.append('lora')
                pending[key] = {**{field: item.get(field) for field in ('path', 'sha256', 'bytes', 'version', 'kind')},
                                'family': w['family'], 'route': w.get('route'), 'component_roles': roles}
        if w.get('recipe') and not w.get('runtime_ready') and 'workflow-runtime' not in pending:
            raise ValueError('缺少本机扩展工作流运行环境，请点击补齐资源自动安装节点与 Python 依赖')
        settings = {'path': '', 'components': {}, 'loras': [], 'workflow_id': id, 'workflow_name': w['name'],
                    'workflow_steps': w['steps'], 'workflow_cfg': w['cfg'], 'workflow_route': w.get('route')}
        if pending:
            settings['pending_workflow_resources'] = pending
        if w.get('advanced'):
            settings['advanced'] = copy.deepcopy(w['advanced'])
        if w['family'] == 'MOSS':
            settings['moss'] = True
        if w.get('director'):
            settings['director'] = w['director']
        if prompt_profile:
            settings['prompt_profile'] = prompt_profile
        if w.get('recipe'):
            settings.update(recipe=w['recipe'], recipe_resources={key: resources[key]['path'] for key in w.get('dependencies', [])})
        for key, role in FIELDS.items():
            if not w.get(key):
                continue
            item = resources[w[key]]
            self.check_component(item, w['family'], role, w.get('route'))
            if role == 'model' and w.get('route') == 'REF2VA':
                role = 'ref_model'
            settings['components'][role] = item['path']
        if w.get('recipe') in {'krea', 'krea-v5'} and not settings['components'].get('style'):
            # 旧 Krea 多阶段组合没有保存该可选组件；有参考图时自动复用已登记的官方 LoRA。
            style = resources.get('krea-style')
            if mode == 'references' and (not style or not style.get('ready')):
                raise ValueError('Krea2 参考图需要 Krea2 Style Reference，请先在模型中心补齐该资源')
            if style and style.get('ready'):
                self.check_component(style, w['family'], 'style', w.get('route'))
                settings['components']['style'] = style['path']
        for lora in w.get('loras', []):
            if lora.get('enabled', True):
                item = resources[lora['id']]
                self.check_component(item, w['family'], 'lora', w.get('route'))
                settings['loras'].append({'path': item['path'], 'strength': float(lora['strength'])})
        return {'id': id, 'name': w['name'], 'family': FAMILIES[w['family']], 'settings': settings, 'steps': w['steps'], 'cfg': w['cfg']}

    def task(self, id):
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', id):
            raise ValueError('资源 ID 无效')
        return self.runtime / (id + '.json')

    def download_task(self, id):
        task = read(self.task(id), {})
        if task.get('state') in ACTIVE_DOWNLOADS and time.time() - task.get('updated', 0) > 90:
            task.update(state='interrupted', speed=0, error='下载已中断，可继续下载')
        return task

    def download_status(self):
        fields = ('id', 'state', 'downloaded', 'total', 'speed', 'route', 'message', 'error', 'updated', 'pause_requested')
        unlocked = adult_video_access.unlocked()
        registered = {} if unlocked else self.load()['resources']
        return {path.stem: {key: task[key] for key in fields if key in task}
                for path in self.runtime.glob('*.json') if re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', path.stem)
                and (unlocked or not adult_video_access.restricted_resource(path.stem, registered.get(path.stem, {})))
                and (task := self.download_task(path.stem))}

    def download_target(self, item, directory=''):
        settings = self.load()['settings']
        folder = str(directory or item.get('directory') or settings['directory']).strip()
        target = (Path(folder).expanduser() if folder else self.model_root / item['category_dir']) / item['filename']
        if item.get('kind') in {'workflow-runtime', 'moss-runtime'}:
            folder_name = 'moss-downloads' if item['kind'] == 'moss-runtime' else 'workflow-downloads'
            return (self.root / 'outputs/runtime' / folder_name / item['version'] / item['filename']).resolve()
        old = read(self.task(item.get('recovered_from') or item['id']), {})
        if old.get('target'):
            saved = Path(old['target'])
            if Path(old['target'] + '.part').is_file() or item.get('kind') == 'directory' and saved.is_dir():
                target = saved
        return target.resolve()

    def start(self, id, directory='', *, spawn=True, item=None):
        if item is None:
            item = self.resources(only=[id]).get(id)
        if not item:
            raise ValueError('资源不存在')
        if item['ready']:
            return
        if item.get('recovered_from'):
            return self.start(item['recovered_from'], directory, spawn=spawn)
        if not item['downloadable']:
            raise ValueError(item['download_reason'])
        path = self.task(id)
        with InterProcessLock(self.runtime / 'targets.lock', 30), InterProcessLock(path.with_suffix('.lock'), 30):
            old = self.download_task(id)
            if old.get('state') in ACTIVE_DOWNLOADS:
                return
            settings = self.load()['settings']
            target = self.download_target(item, directory)
            if target.exists() and item.get('kind') not in {'workflow-runtime', 'moss-runtime', 'directory'}:
                raise ValueError('目标文件已存在，请先识别目录复用，或选择其他位置；不会覆盖现有文件')
            target.parent.mkdir(parents=True, exist_ok=True)
            # 同一目标不允许两个不同资源同时写入。
            for other in self.runtime.glob('*.json') if self.runtime.exists() else []:
                task = self.download_task(other.stem)
                if task.get('id') != id and task.get('target') == str(target) and task.get('state') in ACTIVE_DOWNLOADS:
                    raise ValueError('此目标已有下载任务')
            partial = Path(str(target) + '.part')
            downloaded = partial.stat().st_size if partial.is_file() else 0
            if item.get('kind') == 'directory' and old.get('target') == str(target):
                downloaded = old.get('downloaded', 0)
            task = {'id': id, 'target': str(target), 'state': 'queued', 'downloaded': min(downloaded, item['bytes']), 'speed': 0,
                    'total': item['bytes'], 'updated': time.time(), 'error': '', 'network': settings['network'], 'proxy': settings['proxy']}
            atomic_json(path, task)
        if spawn:
            try:
                options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
                subprocess.Popen([sys.executable, '-m', 'app.workflow_center', '--worker', id, str(self.root), str(self.model_root)],
                                 cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
            except OSError as error:
                task.update(state='failed', error=str(error)); atomic_json(path, task)
                raise ValueError('无法启动下载进程') from error

    def queue_downloads(self, ids):
        if not isinstance(ids, list) or len(ids) > 512 or any(not isinstance(id, str) for id in ids):
            raise ValueError('下载资源列表无效')
        resources = self.resources(only=ids)
        errors = {}
        for id in dict.fromkeys(ids):
            item = resources.get(id)
            try:
                if not item:
                    raise ValueError('资源不存在')
                key = item['download_id']
                # 旧版本可能以别名启动同一套扩展运行时；继续跟踪原进程。
                if item['task'].get('id') and item['task'].get('state') in ACTIVE_DOWNLOADS:
                    continue
                self.start(key, item={**item, 'id': key})
            except (OSError, ValueError) as error:
                errors[id] = str(error)
        return {'tasks': self.download_status(), 'errors': errors,
                'ready': [id for id, item in resources.items() if item['ready']]}

    def remove(self, id, *, confirmed=False, delete_file=False):
        resources = self.resources()
        item = resources.get(id)
        if not item:
            raise ValueError('资源不存在')
        if item.get('recovered_from'):
            raise ValueError('该引用复用目录资源，请在对应的目录资源条目管理下载或文件')
        if item.get('kind') in {'workflow-runtime', 'moss-runtime'}:
            raise ValueError('共享扩展环境按版本管理，不通过模型移除操作删除')
        if item.get('bundled') or item.get('kind') == 'bundled-wildcards':
            raise ValueError('应用配套资源随版本维护，不通过模型移除操作删除')
        delete_file = bool(delete_file or item.get('managed'))
        affected_ids = {id}
        if delete_file and item['path']:
            target = os.path.normcase(str(Path(item['path']).resolve()))
            affected_ids.update(key for key, resource in resources.items() if resource.get('ready') and resource.get('path') and
                                os.path.normcase(str(Path(resource['path']).resolve())) == target)
        affected = [w['name'] for w in self.workflows(resources=resources) if affected_ids.intersection(references(w))]
        if not confirmed:
            return {'confirmation': True, 'affected': affected, 'delete_file': delete_file,
                    'downloadable': item['downloadable'], 'path': item['path']}
        taskfile = self.task(id)
        with InterProcessLock(taskfile.with_suffix('.lock'), 30):
            task = read(taskfile, {})
            if task.get('state') in {'queued', 'downloading', 'verifying'}:
                raise ValueError('请先暂停下载，等待停止后再移除')
            path = Path(item['path']) if item['path'] else None
            if delete_file and path and path.is_file():
                path.unlink()
            elif delete_file and path and path.is_dir() and item.get('kind') == 'directory':
                installed_files = [path / name for name in item.get('files', {})]
                if any(not installed.resolve().is_relative_to(path.resolve()) for installed in installed_files):
                    raise ValueError('模型目录包含非法路径')
                for installed in installed_files:
                    installed.unlink(missing_ok=True)
                    installed.with_name(installed.name + '.part').unlink(missing_ok=True)
                try:
                    path.rmdir()
                except OSError:
                    pass  # 保留该目录中不属于此模型清单的用户文件。
            if task.get('target'):
                Path(task['target'] + '.part').unlink(missing_ok=True)
            taskfile.unlink(missing_ok=True)
            replacement = {'path': '', 'managed': False, 'external': False, 'detached': False} if delete_file else {
                'path': item['path'], 'managed': item.get('managed', False), 'external': item.get('external', False), 'detached': True}
            self.change(lambda data: data['resources'].__setitem__(id, {**data['resources'].get(id, {}), **replacement}))
        return {'removed': True, 'affected': affected}

    def command(self, request):
        action = request.get('action', 'state')
        overview = request.get('overview') is True
        if action == 'hardware_policy':
            from .h3_auto_acceleration import ensure_policy, public_policy, cleanup_retired_vsa
            state = ensure_policy(self.root, desktop=bool(request.get('desktop')))
            if request.get('desktop'):
                from .comfy_client import ComfyClient
                cleanup_retired_vsa(self.root, ComfyClient())
            return public_policy(state)
        if action == 'state':
            return self.state(overview=overview)
        if action == 'download_status':
            return {'tasks': self.download_status()}
        if action == 'queue_downloads':
            return self.queue_downloads(request.get('ids'))
        if action == 'relink':
            self.relink(request['id'], request['path'])
            return self.state(overview=overview)
        if action == 'resource_content':
            from .workflow_prompt_resources import resource_content
            return resource_content(request['id'], self.root)
        if action == 'prepare_moss_prompt':
            from .workflow_prompt_resources import prepare_moss_prompt
            return prepare_moss_prompt(request, self.root)
        if action == 'import':
            result = self.register(request['path'], request.get('family'), request.get('role'))
            return {**result, 'state': self.state(overview=overview)}
        if action == 'resolve_drop':
            files = request.get('files', [])
            if not isinstance(files, list) or len(files) > 256:
                raise ValueError('一次最多拖入 256 个文件')
            found = []
            resources = self.resources(overview=True)
            for file in files:
                for item in resources.values():
                    path = Path(item['path']) if item.get('path') else None
                    if path and path.is_file() and path.name == file.get('name') and path.stat().st_size == file.get('size'):
                        with path.open('rb') as stream:
                            digest = hashlib.sha256(stream.read(65536)).hexdigest()
                        if digest == file.get('header_sha256'):
                            found.append(str(path))
            if not found:
                from .external_models import resolve_dropped_files
                found, _ = resolve_dropped_files(files, self.root)
            return {'paths': list(dict.fromkeys(found))}
        if action in {'save', 'update'}:
            return {'workflow': self.save_workflow(request['workflow'], update=action == 'update'), 'state': self.state(overview=overview)}
        if action == 'default':
            kind, id = request['kind'], request.get('id', '')
            if kind not in {'图片', '视频'}:
                raise ValueError('默认类型无效')
            if id:
                self.resolve(id, kind)
            self.change(lambda data: data['defaults'].__setitem__(kind, id))
        elif action == 'delete_workflow':
            id = request['id']
            def delete(data):
                data['workflows'] = [w for w in data['workflows'] if w['id'] != id]
                data['defaults'] = {kind: '' if value == id else value for kind, value in data['defaults'].items()}
            self.change(delete)
        elif action == 'settings':
            settings = request['settings']
            if settings.get('network') not in {'auto', 'direct', 'proxy'}:
                raise ValueError('下载路由无效')
            if settings['network'] == 'proxy' and not re.match(r'^https?://[^\s]+$', settings.get('proxy', '')):
                raise ValueError('请填写 HTTP / HTTPS 代理地址')
            self.change(lambda data: data['settings'].update({**{k: settings[k] for k in ('directory', 'network', 'proxy', 'auto_scan') if k in settings}, 'routing_version': 1}))
            if settings.get('auto_scan'):
                self.register(settings.get('directory') or str(self.model_root))
        elif action == 'extensions':
            from .workflow_runtime import register
            register(self.root, request['directory'])
        elif action == 'location':
            self.change(lambda data: data['resources'].setdefault(request['id'], {}).update(directory=request.get('directory', '')))
        elif action == 'download':
            self.start(request['id'], request.get('directory', ''))
        elif action == 'pause':
            path = self.task(request['id'])
            with InterProcessLock(path.with_suffix('.lock'), 30):
                task = read(path, {})
                if task.get('state') in ACTIVE_DOWNLOADS:
                    task.update(pause_requested=True, updated=time.time())
                    atomic_json(path, task)
            if overview:
                return {'tasks': self.download_status()}
        elif action == 'replenish':
            w = next((w for w in self.workflows() if w['id'] == request['id']), None)
            if not w:
                raise ValueError('工作流不存在')
            errors = []
            for id in w['missing']:
                try:
                    self.start(id)
                except (ValueError, OSError) as error:
                    errors.append(f'{id}：{error}')
            return {'state': self.state(overview=overview), 'warnings': errors}
        elif action in {'remove', 'delete_model'}:
            return self.remove(request['id'], confirmed=request.get('confirmed') is True, delete_file=action == 'delete_model')
        elif action == 'browse':
            value = request.get('path') or str(self.model_root)
            path = Path(value).expanduser().resolve()
            if not path.is_dir():
                raise ValueError('目录不存在')
            return {'path': str(path), 'parent': str(path.parent),
                    'roots': [str(Path(f'{letter}:/')) for letter in 'CDEFGHIJKLMNOPQRSTUVWXYZ' if Path(f'{letter}:/').is_dir()] if os.name == 'nt' else ['/'],
                    'directories': [p.name for p in path.iterdir() if p.is_dir()],
                    'files': [p.name for p in path.iterdir() if p.suffix.lower() in {'.safetensors', '.gguf'} and p.is_file()]}
        else:
            raise ValueError('不支持的模型中心操作')
        return self.state(overview=overview)


def references(w):
    return list(dict.fromkeys([w[k] for k in FIELDS if w.get(k)] +
        [l['id'] for l in w.get('loras', []) if l.get('enabled', True)] + w.get('dependencies', [])))


def restricted_workflow(workflow, registered):
    return workflow.get('id') in adult_video_access.WORKFLOW_IDS or (
        workflow.get('family') == 'H3' and any(
            adult_video_access.restricted_resource(id, registered.get(id, {})) for id in references(workflow)))


def download_runtime(center, id, task):
    if id == 'moss-runtime':
        from .moss_dependencies import prepare
    else:
        from .workflow_dependencies import prepare
    taskfile = center.task(id)

    def canceled():
        return read(taskfile, {}).get('pause_requested', False)

    def emit(percent, message):
        with InterProcessLock(taskfile.with_suffix('.lock'), 30):
            task.update(state='downloading' if '下载' in message else 'verifying',
                        downloaded=int(task['total'] * percent / 100), message=message, speed=0, updated=time.time(),
                        pause_requested=read(taskfile, {}).get('pause_requested', False))
            atomic_json(taskfile, task)
    try:
        prepare(center.root, emit, canceled)
        task.update(state='completed', downloaded=task['total'], error='', updated=time.time())
    except InterruptedError:
        task.update(state='paused', updated=time.time())
    except Exception as error:
        task.update(state='failed', error=str(error), updated=time.time())
    atomic_json(taskfile, task)


def download_directory(center, id, task, item):
    import requests
    from .model_download_network import configure_session, valid_partial_response
    taskfile = center.task(id)
    target = Path(task['target'])
    session = requests.Session()
    completed = 0

    def update(**changes):
        with InterProcessLock(taskfile.with_suffix('.lock'), 30):
            control = read(taskfile, {})
            task.update(changes, updated=time.time())
            atomic_json(taskfile, {**task, 'pause_requested': control.get('pause_requested', False)})
        if control.get('pause_requested'):
            raise InterruptedError('下载已暂停')

    try:
        for relative, spec in item['files'].items():
            path = target / relative
            if not path.resolve().is_relative_to(target.resolve()) or ':' in relative or '\\' in relative:
                raise ValueError('模型目录包含非法路径')
            from .clone_depth_runtime import matches
            if matches(path, spec, verify_hash=True):
                completed += spec['size']
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_name(path.name + '.part')
            if partial.is_file() and partial.stat().st_size > spec['size']:
                partial.unlink()
            for attempt in range(6):
                offset = partial.stat().st_size if partial.exists() else 0
                update(state='downloading', downloaded=completed+offset, speed=0)
                try:
                    url = spec['urls'][attempt % len(spec['urls'])]
                    route = configure_session(session, task, url)
                    headers = {'Accept-Encoding': 'identity', **({'Range': f'bytes={offset}-'} if offset else {})}
                    if offset < spec['size']:
                        with session.get(url, headers=headers, stream=True, timeout=(15, 30)) as response:
                            response.raise_for_status()
                            if offset and valid_partial_response(response.status_code, response.headers, offset, spec['size']):
                                pass
                            elif offset and response.status_code == 200 and not response.headers.get('Content-Range'):
                                offset = 0
                            elif offset:
                                raise ValueError('模型断点响应不符')
                            start = tick = time.monotonic(); transferred = 0
                            with partial.open('ab' if offset else 'wb') as output:
                                for block in response.iter_content(1024*1024):
                                    if output.tell()+len(block) > spec['size']:
                                        raise ValueError('模型下载大小超过清单')
                                    output.write(block); transferred += len(block)
                                    if time.monotonic()-tick >= .4:
                                        tick = time.monotonic()
                                        update(route=route, downloaded=completed+output.tell(), speed=transferred/max(.01,tick-start))
                    update(state='verifying', speed=0)
                    if not matches(partial, spec, verify_hash=True):
                        if partial.exists() and partial.stat().st_size >= spec['size']:
                            partial.unlink()
                        raise ValueError('模型文件大小或 SHA-256 不符')
                    partial.replace(path)
                    completed += spec['size']
                    break
                except (requests.RequestException, ValueError):
                    if attempt == 5:
                        raise ValueError('模型文件下载失败，请检查来源访问权限及代理后继续重试') from None
            update(downloaded=completed)
        center.change(lambda data: data['resources'].__setitem__(id, {**data['resources'].get(id, {}),
            'path': str(target), 'managed': True, 'external': False, 'detached': False}))
        update(state='completed', speed=0, error='')
    except InterruptedError:
        task.update(state='paused', speed=0, updated=time.time()); atomic_json(taskfile, task)
    except Exception as error:
        task.update(state='failed', speed=0, error=str(error), updated=time.time()); atomic_json(taskfile, task)
    finally:
        session.close()


def _piece_sha256(path, offset, size):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        stream.seek(offset)
        remaining = size
        while remaining:
            block = stream.read(min(8*1024*1024, remaining))
            if not block:
                raise ValueError('资源分卷未完整保存')
            digest.update(block)
            remaining -= len(block)
    return digest.hexdigest()


def download_worker(center, id):
    """单资源进程锁覆盖写入和最终登记，UI 控制使用独立短锁。"""
    import requests
    taskfile = center.task(id)
    with InterProcessLock(taskfile.with_suffix('.worker.lock'), 1):
        task = read(taskfile, {})
        item = center.resources(overview=True, only=[id])[id]
        if item.get('kind') in {'workflow-runtime', 'moss-runtime'}:
            return download_runtime(center, id, task)
        if item.get('kind') == 'directory':
            return download_directory(center, id, task, item)
        target = Path(task['target'])
        partial = Path(str(target) + '.part')
        session = requests.Session()
        from .model_download_network import configure_session, valid_partial_response
        def update(**changes):
            with InterProcessLock(taskfile.with_suffix('.lock'), 30):
                control = read(taskfile, {})
                task.update(changes, updated=time.time(), pause_requested=control.get('pause_requested', False))
                atomic_json(taskfile, task)
            return task.get('pause_requested')
        try:
            if partial.exists() and partial.stat().st_size > item['bytes']:
                partial.unlink()
            pieces = item.get('parts') or [{'size': item['bytes'], 'urls': item['urls']}]
            offset = 0
            for piece in pieces:
                retries = 0
                if (piece.get('sha256') and partial.exists() and partial.stat().st_size >= offset+piece['size']
                        and _piece_sha256(partial, offset, piece['size']) != piece['sha256'].lower()):
                    with partial.open('r+b') as stream:
                        stream.truncate(offset)
                while (partial.stat().st_size if partial.exists() else 0) < offset + piece['size']:
                    current = partial.stat().st_size if partial.exists() else 0
                    if update(state='downloading', speed=0, downloaded=current):
                        update(state='paused'); return
                    local = max(0, current - offset)
                    url = piece['urls'][retries % len(piece['urls'])]
                    try:
                        route = configure_session(session, task, url)
                        source = urlsplit(url).hostname or '下载源'
                        update(route=route, message=f'正在连接 {source}' + (f' · {task["error"]}' if task.get('error') else ''))
                        headers = {'Accept-Encoding': 'identity'}
                        if local:
                            headers['Range'] = f'bytes={local}-'
                        with session.get(url, headers=headers, stream=True, timeout=(15, 20)) as response:
                            response.raise_for_status()
                            if local and not valid_partial_response(response.status_code, response.headers, local, piece['size']):
                                # 源不支持续传，回到当前分卷起点；绝不追加整文件造成损坏。
                                with partial.open('r+b') as stream:
                                    stream.truncate(offset)
                                raise ValueError('下载源未正确响应续传，已重置当前分卷')
                            update(message='', error='')
                            start = time.monotonic(); tick = start; transferred = 0
                            with partial.open('ab') as stream:
                                for chunk in response.iter_content(1024 * 1024):
                                    if not chunk:
                                        continue
                                    if stream.tell() + len(chunk) > offset + piece['size']:
                                        raise ValueError('下载内容超过声明大小')
                                    stream.write(chunk); transferred += len(chunk)
                                    now = time.monotonic()
                                    if now - tick >= .4:
                                        tick = now
                                        if update(downloaded=stream.tell(), speed=transferred / max(.01, now-start)):
                                            update(state='paused', speed=0); return
                                if update(downloaded=stream.tell()):
                                    update(state='paused', speed=0); return
                        if partial.stat().st_size < offset + piece['size']:
                            raise ValueError('连接提前结束，正在续传')
                        if piece.get('sha256') and _piece_sha256(partial, offset, piece['size']) != piece['sha256'].lower():
                            with partial.open('r+b') as stream:
                                stream.truncate(offset)
                            raise ValueError('资源分卷 SHA-256 校验失败，保留此前已完成内容并重试')
                    except (requests.RequestException, ValueError) as error:
                        retries += 1
                        if isinstance(error, requests.Timeout):
                            reason = '连接或读取超时'
                        elif isinstance(error, requests.HTTPError):
                            reason = f'HTTP {error.response.status_code}' if error.response is not None else 'HTTP 请求失败'
                        elif isinstance(error, requests.ConnectionError):
                            reason = '无法连接下载源'
                        elif isinstance(error, requests.RequestException):
                            reason = '下载连接中断'
                        else:
                            reason = str(error)
                        detail = f'{urlsplit(url).hostname or "下载源"}：{reason}'
                        if retries >= 6:
                            raise ValueError(f'下载失败，可继续重试：{detail}') from error
                        message = f'下载源失败，正在切换或续传（{retries}/6） · {detail}'
                        if update(error=detail, message=message, speed=0, downloaded=partial.stat().st_size if partial.exists() else 0):
                            update(state='paused'); return
                offset += piece['size']
            if update(state='verifying', speed=0, downloaded=item['bytes']):
                update(state='paused'); return
            digest = hashlib.sha256()
            tick = time.monotonic()
            with partial.open('rb') as stream:
                while chunk := stream.read(8 * 1024 * 1024):
                    digest.update(chunk)
                    if time.monotonic() - tick > 1:
                        tick = time.monotonic()
                        if update():
                            update(state='paused'); return
            if digest.hexdigest().lower() != item['sha256'].lower():
                partial.unlink(missing_ok=True)
                raise ValueError('SHA-256 校验失败，已清理损坏文件，请重新下载')
            # 文件结构检查与完整哈希都通过，才转为可引用状态。
            from .external_models import _header
            stat = partial.stat()
            # _header 依据扩展名区分 GGUF，暂用目标格式检查。
            if target.suffix.lower() == '.safetensors':
                _header(str(partial), stat.st_size, stat.st_mtime_ns)
            elif target.suffix.lower() == '.gguf':
                import struct
                with partial.open('rb') as stream:
                    prefix = stream.read(24)
                if len(prefix) != 24 or prefix[:4] != b'GGUF' or struct.unpack('<I', prefix[4:8])[0] not in (2, 3) or struct.unpack('<Q', prefix[8:16])[0] == 0:
                    raise ValueError('GGUF 文件结构无效')
            with InterProcessLock(taskfile.with_suffix('.lock'), 30):
                if read(taskfile, {}).get('pause_requested'):
                    task.update(state='paused', speed=0); atomic_json(taskfile, task); return
                if target.exists():
                    raise ValueError('目标文件已存在，已保留原文件及下载分片')
                if os.name == 'nt':
                    partial.rename(target)  # Windows rename 遇到已有目标会失败。
                else:
                    os.link(partial, target)  # 原子创建，避免竞态覆盖已有模型。
                    partial.unlink()
                center.change(lambda data: data['resources'].__setitem__(id, {**data['resources'].get(id, {}),
                    'path': str(target), 'managed': True, 'external': False, 'detached': False}))
                task.update(state='completed', speed=0, error='', updated=time.time())
                atomic_json(taskfile, task)
        except Exception as error:
            update(state='failed', error=str(error), speed=0)
        finally:
            session.close()


if __name__ == '__main__':
    if sys.argv[1] == '--worker':
        download_worker(Center(Path(sys.argv[3]), model_root=Path(sys.argv[4])), sys.argv[2])
    else:
        try:
            print(json.dumps(Center().command(json.loads(sys.argv[1])), ensure_ascii=False))
        except Exception as error:
            print(str(error), file=sys.stderr)
            raise SystemExit(1)
