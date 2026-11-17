"""补齐内置工作流资源的魔塔镜像；逐文件校验、断点保存结果，禁止覆盖不同内容。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
REPO = 'jiangjiang419/minimaxh3'
VERSION = '20261117-workflow-resources-1'
PREFIX = f'https://modelscope.cn/models/{REPO}/resolve/master/workflow-models/{VERSION}/'


def session():
    value = requests.Session()
    value.trust_env = False
    return value


def remote_files():
    with session() as client:
        response = client.get(f'https://modelscope.cn/api/v1/models/{REPO}/repo/files',
                              params={'Revision': 'master', 'Recursive': 'True'}, timeout=(15, 45))
        response.raise_for_status()
        data = response.json()
    if not data.get('Success'):
        raise ValueError('魔塔文件列表查询失败')
    return {item['Path']: item for item in data['Data']['Files'] or []}


def verify_range(url, size, sha256=None):
    with session() as client:
        if size <= 1048576 and sha256:
            response = client.get(url, timeout=(15, 45))
            response.raise_for_status()
            if len(response.content) != size or hashlib.sha256(response.content).hexdigest() != sha256:
                raise ValueError('匿名小文件完整回下载 SHA 不符')
        for start in (0, min(1048576, max(0, size-64))):
            end = min(size-1, start+63)
            with client.get(url, headers={'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'},
                            stream=True, timeout=(15, 45)) as response:
                response.raise_for_status()
                if response.status_code == 200 and len(response.content) == size and sha256:
                    if hashlib.sha256(response.content).hexdigest() != sha256:
                        raise ValueError('匿名全文件响应 SHA 不符')
                    return
                if (response.status_code not in {200, 206} or response.headers.get('Content-Range') != f'bytes {start}-{end}/{size}'
                        or len(response.content) != end-start+1):
                    raise ValueError('匿名下载或续传校验失败：' + urlsplit(url).path)


def main():
    # 此进程只访问魔塔及其对象存储；绕过系统外网代理，避免大型 blob 经代理停滞。
    os.environ['NO_PROXY'] = '*'
    parser = argparse.ArgumentParser()
    parser.add_argument('--publish-missing', action='store_true')
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--apply-catalog', action='store_true')
    parser.add_argument('--avoid-f-drive', action='store_true', help='F盘故障时只复验已上传文件并补传其他可读来源')
    parser.add_argument('--ids', nargs='+', help='只补传指定资源，用于恢复独立批次')
    args = parser.parse_args()
    if args.avoid_f_drive:
        os.environ['PATH'] = os.pathsep.join(p for p in os.environ.get('PATH', '').split(os.pathsep)
                                          if not p.lower().startswith('f:'))
    from app.workflow_center import Center
    center = Center(ROOT)
    catalog = center.catalog()
    resources = center.load()['resources']
    print('正在整理内置资源与本机已登记路径', flush=True)
    files = {}
    for value in resources.values():
        if value.get('filename') and value.get('path'):
            files.setdefault(value['filename'], []).append(Path(value['path']))
    # 仅查找清单中的文件，不上传用户自行导入或测试生成的其他模型。
    names = {x.get('filename') for x in catalog['resources'] if x.get('filename')}
    for base in (Path('D:/2026项目库/10-三条/分镜'),):
        if args.avoid_f_drive and str(base).lower().startswith('f:'):
            continue
        for current, dirs, filenames in os.walk(base, followlinks=False):
            dirs[:] = [] if str(base).startswith('D:') else [d for d in dirs if d not in {'_validation', '_downloads', 'node_packages', '__pycache__'}
                       and not (Path(current)/d).is_symlink() and not (Path(current)/d).is_junction()]
            for name in filenames:
                if name in names:
                    files.setdefault(name, []).append(Path(current)/name)
    remote = remote_files()
    # 魔塔已有的同 SHA 内容可直接建立 LFS 引用，不重新读取/上传数 GB 本地文件。
    from modelscope.hub.api import HubApi
    from modelscope.utils.repo_utils import CommitOperationAdd
    reusable = [item for item in catalog['resources'] if item.get('bytes', 0) and item['bytes'] > 1048576
                and item.get('sha256') and item.get('filename') and not item.get('blocked') and not item.get('parts')
                and item.get('kind') != 'directory' and not any('modelscope.cn' in u for u in item.get('urls', []))
                and f'workflow-models/{VERSION}/{item["id"]}/{item["filename"]}' not in remote]
    if reusable and args.publish_missing:
        api = HubApi(endpoint='https://modelscope.cn')
        available = api._validate_blob(repo_id=REPO, repo_type='model',
                                       objects=[{'oid': r['sha256'], 'size': r['bytes']} for r in reusable])
        operations = []
        for item in reusable:
            if item['sha256'] not in available or available[item['sha256']] is not None:
                continue
            operation = CommitOperationAdd(path_in_repo=f'workflow-models/{VERSION}/{item["id"]}/{item["filename"]}',
                path_or_fileobj=io.BytesIO(), file_hash_info={'file_size': item['bytes'], 'file_hash': item['sha256']})
            operation._upload_mode = 'lfs'
            operation._is_uploaded = True
            operations.append(operation)
        if operations:
            api.create_commit(REPO, operations, commit_message='fix: reuse verified existing workflow model blobs')
            remote = remote_files()
            print(f'已复用 {len(operations)} 个魔塔同 SHA 既有 LFS 内容', flush=True)
    plans, skipped = [], []
    for item in catalog['resources']:
        id = item['id']
        if args.ids and id not in args.ids:
            continue
        if (item.get('bundled') or item.get('kind') in {'bundled-wildcards', 'workflow-runtime', 'moss-runtime'}
                or item.get('parts') or any(urlsplit(u).hostname == 'modelscope.cn' for u in item.get('urls', []))):
            continue
        if item.get('kind') == 'directory':
            for name, spec in item.get('files', {}).items():
                path = Path(resources.get(id, {}).get('path', 'F:/models/LLM/'+item['filename']))/name
                plans.append({'id': id+'/'+name, 'resource': id, 'file': name, 'path': str(path),
                              'size': spec['size'], 'sha256': spec['sha256'], 'destination': f'{id}/{name}'})
            continue
        if not item.get('filename') or not item.get('bytes') or not item.get('sha256'):
            skipped.append({'id': id, 'reason': '未定义精确文件的可选精度条目'})
            continue
        local = resources.get(id, {})
        candidates = [Path(local['path'])] if local.get('path') else []
        candidates += files.get(item['filename'], [])
        candidates.append(ROOT/'vendor/ComfyUI/models'/item['category_dir']/item['filename'])
        candidates.append(ROOT/'app/workflow_resources/originals'/(id+'.json'))
        if args.avoid_f_drive:
            candidates = [p for p in candidates if not str(p).lower().startswith('f:')]
        source = next((p for p in candidates if p.is_file() and p.stat().st_size == item['bytes']), None)
        destination = f'workflow-models/{VERSION}/{id}/{item["filename"]}'
        if source is None and destination not in remote:
            skipped.append({'id': id, 'reason': '缺少匹配大小的本地原文件', 'filename': item['filename'],
                            'size': item['bytes'], 'sha256': item['sha256'], 'source_url': item.get('source_url')})
            continue
        plans.append({'id': id, 'resource': id, 'path': str(source) if source else None, 'size': item['bytes'],
                      'sha256': item['sha256'], 'destination': f'{id}/{item["filename"]}'})
    # 克隆与视频工具的独立模型清单同样不能依赖国外单一来源。
    for manifest in ('openjutsu-models.json', 'clone-models.json'):
        if args.ids:
            continue
        data = json.loads((ROOT/'scripts'/manifest).read_text(encoding='utf-8'))

        def collect(value, keys=()):
            if isinstance(value, dict):
                if value.get('urls') and value.get('size') and value.get('sha256'):
                    if any(urlsplit(u).hostname == 'modelscope.cn' for u in value['urls']):
                        return
                    relative = keys[-1]
                    candidates = [ROOT/'vendor/ComfyUI/models'/relative, ROOT/'models/clone'/relative,
                                  Path('F:/models')/relative]
                    if keys == ('tracking_python_source',):
                        candidates += [ROOT/'outputs/runtime/clone-tracking-downloads/sam2-source.zip',
                                       ROOT/'.tmp/resource307-downloads/sam2-source.zip']
                    if args.avoid_f_drive:
                        candidates = [p for p in candidates if not str(p).lower().startswith('f:')]
                    source = next((p for p in candidates if p.is_file() and p.stat().st_size == value['size']), None)
                    id = manifest + '/' + '/'.join(keys)
                    if not source:
                        skipped.append({'id': id, 'reason': '缺少对应本地原文件'})
                        return
                    plans.append({'id': id, 'resource': id, 'manifest': manifest, 'keys': keys,
                                  'path': str(source), 'size': value['size'], 'sha256': value['sha256'],
                                  'destination': manifest.removesuffix('.json')+'/'+relative})
                else:
                    for key, child in value.items():
                        collect(child, (*keys, key))
        collect(data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    results = {}
    lock = threading.Lock()
    commit_lock = threading.Lock()

    class SerialCommitHub(HubApi):
        def create_commit(self, *values, **options):
            # 并行上传 blob；同一仓库的 Git commit 必须串行，避免魔塔 commit lock busy。
            with commit_lock:
                for attempt in range(5):
                    try:
                        return super().create_commit(*values, **options)
                    except ValueError as error:
                        if 'commit lock busy' not in str(error) or attempt == 4:
                            raise
                        time.sleep(attempt+1)

    def save():
        from app.external_models import atomic_json
        atomic_json(args.output, {'version': VERSION, 'results': results, 'unresolved': skipped})

    def process(plan):
        id = plan['id']
        digest = plan['sha256']
        destination = f'workflow-models/{VERSION}/{plan["destination"]}'
        existing = remote.get(destination)
        if existing and (existing.get('Size') != plan['size'] or existing.get('Sha256') != digest):
            raise ValueError('已存在不同内容，禁止覆盖：' + id)
        if not existing:
            if not args.publish_missing:
                raise ValueError('魔塔缺少资源：' + id)
            if args.avoid_f_drive and str(plan['path']).lower().startswith('f:'):
                raise ValueError('源磁盘暂不可用：' + id)
            source = Path(plan['path'])
            with source.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            if source.stat().st_size != plan['size'] or digest != plan['sha256']:
                raise ValueError('本地完整校验不符：' + id)
            print(f'{id}: 本地校验通过，正在上传 {plan["size"]} 字节', flush=True)
            api = SerialCommitHub(endpoint='https://modelscope.cn')
            api.upload_file(repo_id=REPO, path_or_fileobj=str(source), path_in_repo=destination,
                            repo_type='model', disable_tqdm=True,
                            commit_message='fix: mirror verified workflow resource for automatic preparation')
            existing = remote_files().get(destination)
        if not existing or existing.get('Size') != plan['size'] or existing.get('Sha256') != digest:
            raise ValueError('公开元数据不符：' + id)
        url = PREFIX + plan['destination']
        verify_range(url, plan['size'], digest)
        with lock:
            results[id] = {'resource': plan['resource'], 'file': plan.get('file'), 'size': plan['size'],
                           'sha256': digest, 'url': url, 'anonymous_range': True}
            save()
        print(id + ': 魔塔大小、SHA、匿名下载与续传通过', flush=True)

    save()
    failures = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(process, plan): plan['id'] for plan in sorted(plans, key=lambda x: x['size'])}
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as error:
                failures.append({'id': futures[future], 'error': str(error)})
                print(futures[future] + ': ' + str(error), flush=True)
    if failures:
        (args.output.parent/'failures.json').write_text(json.dumps(failures, ensure_ascii=False, indent=2), encoding='utf-8')
        raise SystemExit('部分资源尚未通过，请检查失败报告')
    if args.apply_catalog:
        path = ROOT/'scripts/workflow-model-catalog.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        for item in data['resources']:
            if item.get('kind') == 'directory':
                for name, spec in item.get('files', {}).items():
                    result = results.get(item['id']+'/'+name)
                    if result:
                        spec['urls'] = list(dict.fromkeys([result['url'], *spec.get('urls', [])]))
            result = results.get(item['id'])
            if result:
                item['urls'] = list(dict.fromkeys([result['url'], *item.get('urls', [])]))
                item.pop('blocked', None)
                item['source'] = '魔搭 / 原作者来源'
                item['note'] = '魔塔原文件完整 SHA-256 与匿名下载已核实，支持自动补齐。'
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        for manifest in ('openjutsu-models.json', 'clone-models.json'):
            path = ROOT/'scripts'/manifest
            data = json.loads(path.read_text(encoding='utf-8'))
            for plan in plans:
                if plan.get('manifest') != manifest:
                    continue
                value = data
                for key in plan['keys']:
                    value = value[key]
                value['urls'] = list(dict.fromkeys([results[plan['id']]['url'], *value['urls']]))
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(f'通过 {len(results)} 项；待明确/获取 {len(skipped)} 项', flush=True)


if __name__ == '__main__':
    main()
