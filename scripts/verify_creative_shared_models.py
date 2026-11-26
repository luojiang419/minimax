"""核验创作工具生图/默认助手依赖；单独记录可选助手版本的镜像状况。"""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
BASE = 'https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/'


@lru_cache(maxsize=None)
def listing(repo, revision, parent):
    query = urllib.parse.urlencode({'Revision': revision, 'Root': parent, 'Recursive': True})
    url = f'https://modelscope.cn/api/v1/models/{repo}/repo/files?{query}'
    with urllib.request.urlopen(url, timeout=60) as response:
        data = json.load(response)
    if not data.get('Success', True):
        raise ValueError('魔塔模型目录查询失败：' + repo)
    return {item['Path']: item for item in data['Data']['Files'] or [] if item['Type'] == 'blob'}


def check(item):
    url = item['urls'][0]
    parts = urllib.parse.urlsplit(url).path.split('/')
    repo, revision, path = '/'.join(parts[2:4]), parts[5], '/'.join(parts[6:])
    asset = listing(repo, revision, path.rpartition('/')[0]).get(path)
    if not asset or asset['Size'] != item['size'] or asset['Sha256'] != item['sha256']:
        raise ValueError('魔塔缺失资源或元数据不符：' + item['id'])
    length = min(4096, item['size'])
    request = urllib.request.Request(url, headers={'Range': f'bytes=0-{length-1}'})
    with urllib.request.urlopen(request, timeout=60) as response:
        block = response.read(length)
        if response.status != 206 or len(block) != length or response.headers.get('Content-Range') != f'bytes 0-{length-1}/{item["size"]}':
            raise ValueError('魔塔匿名分段下载失败：' + item['id'])
    return {'id': item['id'], 'url': url, 'size': item['size'], 'sha256': item['sha256'],
            'metadata_sha256_verified': True, 'anonymous_range': True}


def ensure_cpu(root, upload):
    from app.local_assistant_models import ASSETS, download_urls
    from app.clone_depth_runtime import download_verified
    from scripts.installer.check_h3_release import verify_remote_asset
    from scripts.publish_assistant_gpu_runtime import LICENSE
    spec = {**ASSETS['llama-runtime'], 'urls': download_urls(ASSETS['llama-runtime'])}
    version = 'b12559-win-cpu-x64-1'
    directory = root / 'release/assistant-deps' / version
    if not verify_remote_asset(spec, allow_missing=True):
        if not upload:
            raise ValueError('CPU 助手组件尚未镜像到魔塔')
        directory.mkdir(parents=True, exist_ok=True)
        local = download_verified(spec['urls'][1:], directory / spec['filename'], spec)
        subprocess.run(['modelscope', 'upload', 'jiangjiang419/minimaxh3', str(local), spec['remote_filename'],
                        '--repo-type', 'model', '--commit-message', 'feat: mirror verified CPU assistant runtime',
                        '--endpoint', 'https://modelscope.cn'], check=True)
        verify_remote_asset(spec)
    license_url = BASE + 'assistant-deps/b12559-win-vulkan-x64-1/LICENSE-llama.cpp'
    with urllib.request.urlopen(license_url, timeout=60) as response:
        license_bytes = response.read()
    if hashlib.sha256(license_bytes).hexdigest() != LICENSE['sha256']:
        raise ValueError('llama.cpp 许可摘要不符')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'LICENSE-llama.cpp').write_bytes(license_bytes)
    manifest = {'schema': 1, 'version': version, 'asset': {k: spec[k] for k in ('filename', 'size', 'sha256')},
                'urls': [spec['urls'][0]], 'license': LICENSE}
    (directory / 'manifest.json').write_bytes((json.dumps(manifest, indent=2) + '\n').encode('utf-8'))
    for name in ('LICENSE-llama.cpp', 'manifest.json'):
        path = directory / name
        destination = f'assistant-deps/{version}/{name}'
        asset = {'urls': [BASE + destination], 'size': path.stat().st_size,
                 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        if not verify_remote_asset(asset, allow_missing=True):
            if not upload:
                raise ValueError('CPU 助手组件许可或版本清单未发布')
            subprocess.run(['modelscope', 'upload', 'jiangjiang419/minimaxh3', str(path), destination,
                            '--repo-type', 'model', '--commit-message', 'docs: retain CPU assistant runtime license',
                            '--endpoint', 'https://modelscope.cn'], check=True)
            verify_remote_asset(asset)


def verify(root, upload=False, all_assistants=False):
    root = Path(root)
    ensure_cpu(root, upload)
    resources = {}

    def add(id, spec, required=True):
        for part in spec.get('parts') or [spec]:
            urls = [url for url in part.get('urls', []) if urllib.parse.urlsplit(url).hostname == 'modelscope.cn']
            if not urls:
                raise ValueError('依赖缺少魔塔源：' + id)
            resources[urls[0]] = {'id': id + '/' + part.get('name', ''), 'urls': urls,
                                  'size': part['size'], 'sha256': part['sha256'], 'required': required}

    for filename in ('h3-dependencies.json', 'qwen21-dependencies.json', 'minimax-image-dependencies.json',
                     'qwen21-background-dependencies.json', 'minimax-image-models.json', 'qwen21-models.json'):
        data = json.loads((root / 'scripts' / filename).read_text(encoding='utf-8'))
        for name in ('nodes', 'backend', 'archive'):
            if name in data:
                add(filename + '/' + name, data[name])
        for name, spec in data.get('models', {}).items():
            add(filename + '/' + name, spec)
    from app.local_assistant_models import ASSETS, download_urls
    defaults = {'llama-runtime', 'llama-runtime-vulkan', 'qwen35-9b-heretic', 'qwen35-9b-heretic-mmproj',
                'qwen35-9b-q4', 'qwen35-9b-mmproj', 'qwen3-4b-instruct'}
    for name, spec in ASSETS.items():
        add('assistant/' + name, {**spec, 'urls': download_urls(spec)}, all_assistants or name in defaults)
    def inspect(item):
        try:
            return {**check(item), 'required': item['required']}
        except Exception as error:
            return {'id': item['id'], 'url': item['urls'][0], 'verified': False, 'error': str(error), 'required': item['required']}
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(inspect, resources.values()))
    return {'verified': all(item.get('verified', True) or not item['required'] for item in results),
            'all_catalog_assets_available': all(item.get('verified', True) for item in results),
            'optional_unavailable': [item['id'] for item in results if item.get('verified') is False and not item['required']],
            'assets': results, 'unique_assets': len(results),
            'cpu_runtime_full_download_verified': True,
            'method': 'all size/SHA-256 metadata plus anonymous Range; CPU runtime full SHA-256'}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--publish-missing', action='store_true')
    parser.add_argument('--all-assistants', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = verify(args.root, args.publish_missing, args.all_assistants)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    if not report['verified']:
        for item in report['assets']:
            if item.get('verified') is False:
                print(json.dumps(item, ensure_ascii=False), flush=True)
        raise SystemExit('共享资源尚未全部公开可用')
    print(f'共享模型与依赖公开校验通过：{report["unique_assets"]} 项', flush=True)
