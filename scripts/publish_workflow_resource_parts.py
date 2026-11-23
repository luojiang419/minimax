"""按可恢复小分卷发布大型工作流权重；保留原整文件大小和 SHA-256。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
VERSION = '20261117-workflow-resources-2'
REPO = 'jiangjiang419/minimaxh3'
PREFIX = f'https://modelscope.cn/models/{REPO}/resolve/master/workflow-models/{VERSION}/'


def digest_file(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def prepare_model(id, spec, source, cache, chunk_size, previous=None):
    """先完整验证源文件，才允许上传任何分卷。恢复时按快照复用清单。"""
    source = Path(source).resolve()
    stat = source.stat()
    if stat.st_size != spec['bytes']:
        raise ValueError('原文件大小不符：' + id)
    if (previous and previous['sha256'] == spec['sha256'] and previous['bytes'] == spec['bytes']
            and previous['source'] == str(source) and previous['mtime_ns'] == stat.st_mtime_ns):
        return previous
    cache = Path(cache).resolve()
    folder = cache/id
    folder.mkdir(parents=True, exist_ok=True)
    full = hashlib.sha256()
    parts = []
    offset = 0
    with source.open('rb') as stream:
        while offset < stat.st_size:
            name = spec['filename']+f'.part{len(parts):04d}'
            target = folder/name
            temporary = target.with_suffix(target.suffix+'.preparing')
            if not target.resolve().is_relative_to(cache):
                raise ValueError('分卷路径越界')
            digest = hashlib.sha256()
            size = min(chunk_size, stat.st_size-offset)
            remaining = size
            with temporary.open('wb') as output:
                while remaining:
                    block = stream.read(min(8*1024*1024, remaining))
                    if not block:
                        raise ValueError('源模型提前结束：' + id)
                    output.write(block)
                    full.update(block)
                    digest.update(block)
                    remaining -= len(block)
            temporary.replace(target)
            parts.append({'name': name, 'size': size, 'sha256': digest.hexdigest(), 'offset': offset,
                          'path': str(target), 'urls': [PREFIX+id+'/'+name]})
            offset += size
    if full.hexdigest() != spec['sha256'] or source.stat().st_mtime_ns != stat.st_mtime_ns:
        raise ValueError('原文件完整 SHA-256 不符或读取期间变化：' + id)
    return {'id': id, 'filename': spec['filename'], 'bytes': stat.st_size, 'sha256': full.hexdigest(),
            'source': str(source), 'mtime_ns': stat.st_mtime_ns, 'parts': parts}


def restore_part(model, part):
    """只重建尚未公开且缺失的缓存分卷，已上传部分无需重新读取源文件。"""
    path = Path(part['path'])
    if path.is_file() and path.stat().st_size == part['size'] and digest_file(path) == part['sha256']:
        return path
    source = Path(model['source'])
    stat = source.stat()
    if stat.st_size != model['bytes'] or stat.st_mtime_ns != model['mtime_ns']:
        raise ValueError('恢复时原文件已变化：' + model['id'])
    path.parent.mkdir(parents=True, exist_ok=True)
    with source.open('rb') as stream, path.open('wb') as output:
        stream.seek(part['offset'])
        remaining = part['size']
        while remaining:
            block = stream.read(min(8*1024*1024, remaining))
            if not block:
                raise ValueError('恢复分卷时源文件提前结束')
            output.write(block)
            remaining -= len(block)
    if digest_file(path) != part['sha256']:
        raise ValueError('恢复分卷 SHA-256 不符')
    return path


def apply_catalog(root, models):
    from app.external_models import atomic_json
    path = root/'scripts/workflow-model-catalog.json'
    catalog = json.loads(path.read_text(encoding='utf-8'))
    for item in catalog['resources']:
        model = models.get(item['id'])
        if not model:
            continue
        if item['bytes'] != model['bytes'] or item['sha256'] != model['sha256']:
            raise ValueError('分卷与当前模型目录不匹配：' + item['id'])
        item['parts'] = [{key: part[key] for key in ('name', 'size', 'sha256', 'urls')} for part in model['parts']]
        item.pop('urls', None)
        item.pop('blocked', None)
        item['source'] = '魔搭'
        item['note'] = '支持分卷恢复；下载完成后校验原始完整模型。'
    atomic_json(path, catalog)


def wait_public_part(destination, part, existing=None):
    """提交成功与公开树更新可能短暂不同步；只读复验，绝不覆盖不同内容。"""
    from scripts.publish_workflow_resources import remote_files, verify_range
    import requests
    last_error = None
    for attempt in range(6):
        asset = existing if attempt == 0 and existing else remote_files().get(destination)
        if asset:
            if asset['Size'] != part['size'] or asset['Sha256'] != part['sha256']:
                raise ValueError('魔塔存在不同内容，禁止覆盖：' + destination)
            try:
                verify_range(part['urls'][0], part['size'], part['sha256'])
                return
            except (requests.RequestException, ValueError) as error:
                last_error = error
        else:
            last_error = ValueError('分卷尚未出现在公开元数据中')
        if attempt < 5:
            time.sleep(min(3, attempt+1))
    raise ValueError('分卷尚未通过公开校验：' + destination) from last_error


def main():
    os.environ['NO_PROXY'] = '*'
    os.environ['PATH'] = os.pathsep.join(p for p in os.environ.get('PATH', '').split(os.pathsep)
                                      if not p.lower().startswith('f:'))
    parser = argparse.ArgumentParser()
    parser.add_argument('--sources', type=Path)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--prepare', action='store_true')
    parser.add_argument('--upload', action='store_true')
    parser.add_argument('--apply-catalog', action='store_true')
    parser.add_argument('--workers', type=int, default=6)
    parser.add_argument('--chunk-mib', type=int, default=256)
    args = parser.parse_args()
    from app.external_models import atomic_json
    plan = json.loads(args.plan.read_text(encoding='utf-8')) if args.plan.exists() else {'version': VERSION, 'models': {}}
    if plan['version'] != VERSION:
        raise ValueError('分卷清单版本不同，禁止复用旧暂存目录')
    cache = ROOT/'.tmp/resource307-parts'
    if args.prepare:
        sources = json.loads(args.sources.read_text(encoding='utf-8'))
        catalog = json.loads((ROOT/'scripts/workflow-model-catalog.json').read_text(encoding='utf-8'))
        specs = {item['id']: item for item in catalog['resources']}
        for id, source in sources.items():
            print(f'{id}: 正在校验完整原文件并准备分卷', flush=True)
            model = prepare_model(id, specs[id], source, cache, args.chunk_mib*1048576, plan['models'].get(id))
            plan['models'][id] = model
            atomic_json(args.plan, plan)
            print(f'{id}: 完整 SHA-256 通过，{len(model["parts"])} 个分卷', flush=True)
    if args.apply_catalog:
        apply_catalog(ROOT, plan['models'])
    if not args.upload:
        return
    from scripts.publish_workflow_resources import remote_files
    from modelscope.hub.api import HubApi
    import modelscope.hub.api as api_module
    commit_lock = threading.Lock()
    state_lock = threading.RLock()
    local = threading.local()
    remote = remote_files()
    state = {'version': VERSION, 'complete': {}, 'active': {}, 'failed': {},
             'total_bytes': sum(model['bytes'] for model in plan['models'].values()),
             'total_parts': sum(len(model['parts']) for model in plan['models'].values())}
    last_saved = [0.0]

    def save(force=False):
        with state_lock:
            if force or time.monotonic()-last_saved[0] >= 2:
                state['completed_bytes'] = sum(part['size'] for part in state['complete'].values())
                state['updated'] = time.time()
                atomic_json(args.report, state)
                last_saved[0] = time.monotonic()

    original_tqdm = api_module.tqdm

    class Progress(original_tqdm):
        def update(self, value=1):
            result = super().update(value)
            self._task_sent = getattr(self, '_task_sent', 0)+value
            now = time.monotonic()
            if now-getattr(self, '_task_tick', 0) >= .5 and getattr(local, 'key', None):
                self._task_tick = now
                with state_lock:
                    state['active'][local.key] = {'sent': self._task_sent, 'size': self.total}
                    save()
            return result

    api_module.tqdm = Progress

    class SerialHub(HubApi):
        def create_commit(self, *values, **options):
            with commit_lock:
                for attempt in range(5):
                    try:
                        return super().create_commit(*values, **options)
                    except ValueError as error:
                        if 'commit lock busy' not in str(error) or attempt == 4:
                            raise
                        time.sleep(attempt+1)

    def publish(model, part):
        key = model['id']+'/'+part['name']
        local.key = key
        destination = f'workflow-models/{VERSION}/'+key
        existing = remote.get(destination)
        if existing and (existing['Size'] != part['size'] or existing['Sha256'] != part['sha256']):
            raise ValueError('魔塔已存在不同分卷，禁止覆盖：' + key)
        if not existing:
            source = restore_part(model, part)
            api = SerialHub(endpoint='https://modelscope.cn')
            api.upload_file(repo_id=REPO, path_or_fileobj=str(source), path_in_repo=destination,
                            disable_tqdm=True, commit_message='fix: publish resumable workflow model part')
        wait_public_part(destination, part, existing)
        with state_lock:
            state['complete'][key] = {'size': part['size'], 'sha256': part['sha256'], 'url': part['urls'][0]}
            state['active'].pop(key, None)
            save(True)
            print(f'已验证 {len(state["complete"])}/{state["total_parts"]} 个分卷 · {state["completed_bytes"]/1073741824:.2f} GiB', flush=True)
        # 仅删除当前专用缓存中的已公开且校验通过分卷；原模型、输入输出均保留。
        path = Path(part['path'])
        if path.resolve().is_relative_to(cache.resolve()) and path.is_file() and not path.is_symlink():
            path.unlink()

    save(True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(publish, model, part): model['id']+'/'+part['name']
                   for model in plan['models'].values() for part in model['parts']}
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as error:
                with state_lock:
                    state['failed'][futures[future]] = str(error)
                    state['active'].pop(futures[future], None)
                    save(True)
                print('分卷暂未完成：'+futures[future]+' · '+str(error), flush=True)
    if state['failed']:
        raise SystemExit('仍有分卷未完成，重新运行 --upload 可复用全部已完成内容')
    print('全部模型分卷公开校验完成', flush=True)


if __name__ == '__main__':
    main()
