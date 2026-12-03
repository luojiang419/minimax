"""安装已验证的应用载荷，或把本地 ZIP 交给节点原有 Linux 更新器。"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import sys
import zipfile
from pathlib import Path

BUNDLE = Path(__file__).resolve().parent
ROOT = Path('/root/minimax-node')
COMFY = Path('/root/minimax-comfy')
ASSET_SHA256 = '93a8216d42d82de024f808d49be854ab33cae6b59b2d9ff1ec724fe1e01cba97'


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify(bundle):
    manifest = load(bundle / 'build-manifest.json')
    spec = manifest['asset']
    asset = bundle / f"minimax-server-linux-{manifest['version']}.zip"
    if asset.name != spec['name'] or asset.stat().st_size != spec['size'] or spec['sha256'] != ASSET_SHA256 or digest(asset) != ASSET_SHA256:
        raise ValueError('原始应用 ZIP 的名称、大小或 SHA-256 与构建清单不一致')
    with zipfile.ZipFile(asset) as archive:
        receipt = json.loads(archive.read('linux-release.json'))
        files = receipt['files']
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != {'linux-release.json', *files}:
            raise ValueError('应用载荷文件列表与构建凭据不一致')
        if (receipt != load(bundle / 'linux-build-receipt.json') or
                receipt['version'] != manifest['version'] or receipt['platform'] != 'linux_x86_64'):
            raise ValueError('应用构建凭据或 Linux 版本不一致')
        for name, expected in files.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != expected:
                raise ValueError(f'应用文件 SHA-256 不一致：{name}')
        web = json.loads(archive.read('web/studio/manifest.json'))
        for name, expected in web.items():
            if files.get('web/' + name) != expected:
                raise ValueError(f'Web 清单 SHA-256 不一致：{name}')
        for name in ('scripts/h3-dependencies.json', 'scripts/h3-linux-dependencies.json', 'app/linux_dependencies.py',
                     'deployment/run_service.py', 'deployment/start-node.sh'):
            if name not in files:
                raise ValueError(f'应用包缺少依赖启动入口：{name}')
        dependency = json.loads(archive.read('scripts/h3-linux-dependencies.json'))
        linux = json.loads(archive.read('linux-version.json'))
        studio = json.loads(archive.read('web/studio/version.json'))
        if (linux['version'] != receipt['version'] or dependency['version'] != receipt['dependency_version']
                or dependency['platform'] != receipt['platform']):
            raise ValueError('包内版本或依赖快照不一致')
    print(f"Linux {linux['version']} / Web {studio['version']}；{len(files)} 项应用文件、{len(web)} 项 Web 资源；"
          f"依赖 {dependency['version']} / ComfyUI {dependency['comfy_version']}")
    return manifest, asset, receipt


def prepare(bundle, asset, root, comfy):
    if root.exists() or comfy.exists():
        raise ValueError('首次部署要求 /root/minimax-node 和 /root/minimax-comfy 不存在；已有节点请用 upgrade')
    root.mkdir()
    with zipfile.ZipFile(asset) as archive:
        for name in json.loads(archive.read('linux-release.json'))['files']:
            archive.extract(name, root)
    for folder in ('config', 'data', 'logs', 'models', 'vendor', 'outputs/web', 'outputs/runtime', 'gateway-runtime'):
        (root / folder).mkdir(parents=True, exist_ok=True)
    shutil.copytree(bundle / 'bootstrap', root, dirs_exist_ok=True)
    shutil.copyfile(root / 'deployment/node-env.example.json', root / 'deployment/node-env.json')
    for folder in ('input', 'output', 'models', 'custom_nodes'):
        (comfy / folder).mkdir(parents=True)
    conf = root / 'deployment/supervisord.ini'
    with conf.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\n[include]\nfiles=server-updater.conf\n')
    for name in ('deployment/start-node.sh', 'deployment/autodl.sh'):
        (root / name).chmod(0o755)
    print(f'部署目录已初始化：{root}。未安装主机依赖、未启动服务；请继续按 README.md 配置。')


def queue_upgrade(root, manifest, asset):
    if (root / 'config/public-release.json').exists():
        raise ValueError('这是完整节点包，不能用于公开视频／克隆精简版')
    sys.path.insert(0, str(root))
    from app.linux_updates import UpdateEngine, validate_manifest, version, write_json
    from app.process_lock import InterProcessLock

    engine = UpdateEngine(root)
    if version(engine.current()) >= version(manifest['version']):
        print(f'当前 Linux {engine.current()} 已不低于交付版本，不做覆盖。')
        return
    validate_manifest(manifest)
    engine.inspect_archive(asset, manifest)
    folder = engine.folder
    with InterProcessLock(folder / 'updater.lock', 1):
        if any((folder / name).exists() for name in ('transaction.json', 'pending.json', 'request.json')):
            raise ValueError('已有更新事务或请求，请先完成当前更新')
        shutil.copyfile(asset, folder / asset.name)
        engine.status('downloaded', '本地部署包已验证，等待原更新器安装',
                      latestVersion=manifest['version'], available=True, downloaded=True, progress=100,
                      failedVersion=None, error=None)
        write_json(folder / 'pending.json', {'manifest': manifest, 'install': True,
                                           'confirmed': True, 'automatic': False})
    print('本地应用包已入队；请立即通过 Supervisor 启动 linux-updater，查看更新和服务状态。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('verify', 'prepare', 'upgrade'))
    args = parser.parse_args()
    if args.action != 'verify' and (platform.system() != 'Linux' or platform.machine() != 'x86_64' or sys.version_info[:2] != (3, 12)):
        parser.error('部署要求 Linux x86_64 和 Python 3.12')
    manifest, asset, _ = verify(BUNDLE)
    if args.action == 'prepare':
        prepare(BUNDLE, asset, ROOT, COMFY)
    if args.action == 'upgrade':
        queue_upgrade(ROOT, manifest, asset)


if __name__ == '__main__':
    main()
