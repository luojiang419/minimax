"""先上传创作依赖包并匿名完整校验，最后发布不可覆盖的版本清单。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.creative_resources import MANIFEST, REPO, load_manifest, valid_tree
from scripts.installer.check_h3_release import sha256, verify_remote_asset


def read_remote(url):
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def publish(root=ROOT, bundle=None, upload=False):
    root = Path(root)
    manifest = load_manifest(root)
    base = f'https://modelscope.cn/models/{REPO}/resolve/master/'
    remote_path = f'h3-deps/{manifest["version"]}/manifest.json'
    url = base + remote_path
    remote = read_remote(url)
    if remote is not None and remote != manifest:
        raise ValueError('魔塔存在不同内容的同版本创作资源，禁止覆盖')
    specs = manifest['resources']
    if upload:
        if bundle is None:
            bundle = root / 'release/h3-deps' / manifest['version']
        bundle = Path(bundle)
        for spec in specs.values():
            asset_folder = root / 'release/h3-deps' / spec['version'] if spec.get('version') and spec['version'] != manifest['version'] else bundle
            path = asset_folder / spec['urls'][0].rsplit('/', 1)[1]
            if path.stat().st_size != spec['size'] or sha256(path) != spec['sha256']:
                raise ValueError('本地创作依赖包大小或 SHA-256 不符')
    results = []
    for name, spec in specs.items():
        available = verify_remote_asset(spec, allow_missing=True)
        if not available:
            if not upload:
                raise ValueError('创作资源尚未公开：' + name)
            asset_folder = root / 'release/h3-deps' / spec['version'] if spec.get('version') and spec['version'] != manifest['version'] else bundle
            local = asset_folder / spec['urls'][0].rsplit('/', 1)[1]
            subprocess.run(['modelscope', 'upload', REPO, str(local), spec['urls'][0][len(base):],
                            '--repo-type', 'model', '--commit-message', f'feat: creative tools resources {manifest["version"]}',
                            '--endpoint', 'https://modelscope.cn'], check=True)
            verify_remote_asset(spec)
        results.append({'resource': name, 'size': spec['size'], 'sha256': spec['sha256'],
                        'url': spec['urls'][0], 'anonymous_full_download': True})
        print(f'{name}: 公开完整下载 SHA-256 校验通过', flush=True)
    # SAM 的非 PyTorch 依赖也必须可下载，完整快照复用现有魔塔版本。
    shared = json.loads((root / manifest['shared']['sam_python']).read_text(encoding='utf-8'))
    verify_remote_asset(shared['archive'])
    from scripts.verify_creative_shared_models import verify as verify_shared
    shared_models = verify_shared(root, upload=upload)
    if not shared_models['verified']:
        raise ValueError('共享图片/助手模型尚未全部公开，不可确认完整创作资源交付')
    if remote is None:
        if not upload:
            raise ValueError('创作资源版本清单尚未公开')
        subprocess.run(['modelscope', 'upload', REPO, str(root / MANIFEST), remote_path,
                        '--repo-type', 'model', '--commit-message', f'docs: creative tools manifest {manifest["version"]}',
                        '--endpoint', 'https://modelscope.cn'], check=True)
    if read_remote(url) != manifest:
        raise ValueError('创作资源清单公开回读不一致')
    return {'version': manifest['version'], 'verified': True, 'manifest_url': url, 'resources': results,
            'shared_python_version': shared['version'], 'shared_python_anonymous_full_download': True,
            'shared_models': shared_models}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--publish', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = publish(args.root, args.bundle, args.publish)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False), flush=True)
