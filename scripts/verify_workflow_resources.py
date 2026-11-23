"""发布门禁：所有可用内置资源必须有已核实魔塔源，预设不得引用缺失资源。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import time
from urllib.parse import unquote, urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def collect(root=ROOT):
    from app.workflow_center import Center, references
    center = Center(root)
    catalog = center.catalog()
    resources = {item['id']: item for item in catalog['resources']}
    required = {id for w in catalog['presets'] if w.get('supported') for id in references(w)}
    assets, unavailable, bundled = [], [], []

    def add(id, spec):
        urls = [u for u in spec.get('urls', []) if urlsplit(u).hostname == 'modelscope.cn']
        if not urls or not isinstance(spec.get('size'), int) or not spec.get('sha256'):
            raise ValueError('资源缺少魔塔来源或完整性信息：' + id)
        assets.append({'id': id, 'url': urls[0], 'size': spec['size'], 'sha256': spec['sha256']})

    for id, item in resources.items():
        if item.get('bundled'):
            path = root/'app/workflow_resources'/item['filename']
            if path.stat().st_size != item['bytes'] or hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
                raise ValueError('随包资源校验失败：' + id)
            bundled.append(id)
        elif item.get('kind') == 'bundled-wildcards':
            folder = root/'app/workflow_resources/wildcards'
            groups = json.loads((folder/'groups.json').read_text(encoding='utf-8'))
            hashes = json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
            files = groups.get(id, {}).get('files', [])
            if not files or any(hashlib.sha256((folder/name).read_bytes()).hexdigest() != hashes.get(name) for name in files):
                raise ValueError('随包词库缺失：' + id)
            bundled.append(id)
        elif item.get('blocked') or not item.get('filename'):
            if id in required:
                raise ValueError('可用预设引用了未公开资源：' + id)
            unavailable.append(id)
        elif item.get('kind') == 'directory':
            for name, spec in item['files'].items():
                add(id+'/'+name, spec)
        elif item.get('parts'):
            if (any(not isinstance(part.get('size'), int) or part['size'] <= 0 for part in item['parts'])
                    or sum(part['size'] for part in item['parts']) != item.get('bytes')):
                raise ValueError('模型分卷总大小与完整模型不一致：' + id)
            for n, spec in enumerate(item['parts']):
                add(id+f'/part{n}', spec)
        else:
            add(id, {**item, 'size': item.get('bytes')})

    # 运行时、后端、克隆、模型及启动器全部使用各自完整清单，保留原有版本约束。
    manifests = sorted(root.glob('scripts/*.json'))
    for path in manifests:
        if path.name in {'h3-vsa-models.json', 'workflow-model-catalog.json'}:
            continue  # 退役研究资源不对外提供；工作流目录已按其专有结构逐项检查。
        data = json.loads(path.read_text(encoding='utf-8'))

        def walk(value, keys=()):
            if isinstance(value, dict):
                if value.get('urls') and value.get('size') and value.get('sha256'):
                    add(path.name+'/'+'.'.join(keys), value)
                else:
                    for key, child in value.items():
                        walk(child, (*keys, key))
            elif isinstance(value, list):
                for n, child in enumerate(value):
                    walk(child, (*keys, str(n)))
        walk(data)
    return {'resources': len(resources), 'supported_workflows': sum(bool(w.get('supported')) for w in catalog['presets']),
            'bundled': bundled, 'unavailable_optional': unavailable, 'assets': assets}


def verify_asset_range(asset):
    """仅对网络中断限次重试；大小、SHA或Range不符仍直接拒绝。"""
    from scripts.publish_workflow_resources import verify_range
    for attempt in range(3):
        try:
            verify_range(asset['url'], asset['size'], asset['sha256'])
            return
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as error:
            if attempt == 2:
                raise ValueError(f'魔塔匿名下载网络校验失败：{asset["id"]}；'
                                 f'{urlsplit(asset["url"]).hostname}；{error}') from error
            print(f'公开下载网络中断，正在重试（{attempt + 1}/2）：{asset["id"]}', flush=True)
            time.sleep(0.5 * (attempt + 1))


def verify_remote(report):
    grouped = {}
    for asset in report['assets']:
        parts = unquote(urlsplit(asset['url']).path).split('/')
        if len(parts) < 7 or parts[1] != 'models' or parts[4] != 'resolve':
            raise ValueError('魔塔 URL 格式错误：' + asset['id'])
        key = ('/'.join(parts[2:4]), parts[5])
        grouped.setdefault(key, []).append((asset, '/'.join(parts[6:])))

    def check_group(entry):
        (repo, revision), assets = entry
        with requests.Session() as client:
            client.trust_env = False
            response = client.get(f'https://modelscope.cn/api/v1/models/{repo}/repo/files',
                                  params={'Revision': revision, 'Recursive': 'True'}, timeout=(15, 45))
            response.raise_for_status()
            data = response.json()
            if not data.get('Success'):
                raise ValueError('魔塔公开清单查询失败：' + repo)
            files = {item['Path']: item for item in data['Data']['Files'] or []}
            verified = []
            for asset, name in assets:
                remote = files.get(name)
                if not remote or remote.get('Size') != asset['size'] or remote.get('Sha256') != asset['sha256']:
                    raise ValueError('魔塔文件不存在或大小/SHA 不符：' + asset['id'])
                verify_asset_range(asset)
                verified.append(asset['id'])
        return verified

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(check_group, grouped.items()))
    report['remote_verified'] = sum(len(items) for items in results)
    report['repository_revisions'] = len(grouped)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--verify-remote', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = collect(args.root)
    if args.verify_remote:
        verify_remote(report)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'assets'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
