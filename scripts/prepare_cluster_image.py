"""清空镜像中的生成数据与可再生缓存；保留模型、应用、已安装依赖和密钥配置。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import time
from pathlib import Path

RUNTIME_KEEP = {'gpu-runtimes', 'linux-dependencies', 'openjutsu-linux'}
MEDIA = {'.mp4', '.mov', '.mkv', '.webm', '.png', '.jpg', '.jpeg', '.webp', '.gif', '.wav', '.mp3', '.flac', '.m4a', '.npy', '.npz', '.latent'}


def files_under(root):
    if not root.is_dir() or root.is_symlink():
        return
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [name for name in dirs if not (Path(directory) / name).is_symlink()]
        for name in files:
            path = Path(directory) / name
            if path.is_file() and not path.is_symlink():
                yield path


def auth_fingerprint(database):
    if not database.is_file():
        return None
    with sqlite3.connect(database) as db:
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        rows = {name: db.execute('SELECT * FROM ' + name + ' ORDER BY 1').fetchall() for name in ('api_keys', 'qwen_api_settings') if name in names}
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def prepare_image(root, comfy, *, apply=False, system_caches=False):
    root, comfy = Path(root).resolve(), Path(comfy).resolve()
    if root == Path(root.anchor) or comfy == Path(comfy.anchor) or root == comfy:
        raise ValueError('清理根目录无效')
    if not (root / 'app/server.py').is_file() or not (comfy / 'main.py').is_file():
        raise ValueError('应用或 ComfyUI 目录不匹配')
    output, runtime = root / 'outputs', root / 'outputs/runtime'
    if output.is_symlink() or runtime.is_symlink():
        raise ValueError('输出目录不能是软链接')
    image_db = output / 'image-studio/jobs.sqlite3'
    auth_before = auth_fingerprint(image_db)
    # 配置中的星级/生成记录属于本轮明确清除范围，其他配置逐文件核对。
    data_config = {'work-ratings.sqlite3', 'work-ratings.sqlite3-wal', 'work-ratings.sqlite3-shm', 'native-batch-runs.json', 'cloud-h3-tasks.json', 'cloud-h3-tasks.json.bak', 'workbench-upscales.json', 'workbench-upscales.json.bak'}
    protected = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files_under(root / 'config') if p.name not in data_config}
    report = {'started_at': time.time(), 'dry_run': not apply, 'removed_files': 0, 'removed_bytes': 0,
              'free_before': shutil.disk_usage(root).free, 'auth_before': auth_before, 'targets': [], 'retained_bytecode': []}

    def remove(path, allowed):
        path, allowed = Path(path), Path(allowed).resolve()
        # 只删除白名单目录中的条目；软链接只删除链接自身。
        if not path.parent.resolve().is_relative_to(allowed) or path == allowed:
            raise ValueError('清理路径越界：' + str(path))
        try:
            info = path.lstat()
        except FileNotFoundError:
            return
        report['targets'].append(str(path))
        if stat.S_ISLNK(info.st_mode):
            if apply:
                path.unlink()
            report['removed_files'] += 1
        elif stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                remove(child, allowed)
            if apply:
                path.rmdir()
        elif stat.S_ISREG(info.st_mode):
            report['removed_files'] += 1
            report['removed_bytes'] += info.st_size
            if apply:
                path.unlink()

    def clear(directory):
        directory = Path(directory)
        if directory.is_symlink():
            raise ValueError('清理目录不能是软链接：' + str(directory))
        if directory.is_dir():
            for child in list(directory.iterdir()):
                remove(child, directory)

    if output.exists():
        for path in list(output.iterdir()):
            if path.is_symlink():
                remove(path, output)
                continue
            if path.name == 'runtime':
                continue
            if path.name == 'image-studio':
                for child in list(path.iterdir()):
                    if child.name not in {'jobs.sqlite3', 'jobs.sqlite3-wal', 'jobs.sqlite3-shm'}:
                        remove(child, path)
                if image_db.exists() and apply:
                    with sqlite3.connect(image_db) as db:
                        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                        for name in ('jobs', 'images'):
                            if name in names:
                                db.execute('DELETE FROM ' + name)
                        db.commit()
                        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                        db.execute('VACUUM')
                continue
            remove(path, output)
    for path in (comfy / 'input', comfy / 'output', comfy / 'temp'):
        clear(path)
    for name in ('input', 'output', 'temp'):
        old = root / 'vendor/ComfyUI' / name
        if old.is_dir() and not old.is_symlink():
            clear(old)
    if runtime.exists():
        for path in list(runtime.iterdir()):
            if path.name in RUNTIME_KEEP:
                continue
            if path.name == 'server-updates':
                for name in ('backups', 'staging', 'downloads', 'active-requests'):
                    clear(path / name)
                continue
            if path.is_dir() and not path.is_symlink():
                remove(path, runtime)
            elif path.suffix in MEDIA or path.suffix in {'.zip', '.gz', '.tar', '.py', '.before'} or path.name in {'video-model-resident.json', 'model-hash-cache.json'}:
                remove(path, runtime)
    for name in data_config:
        remove(root / 'config' / name, root / 'config')
    # Python 字节码可重建；不触碰包源码、动态库及权重。
    for base in (root / 'app', root / 'scripts', root / 'venv', comfy, *[runtime / n for n in RUNTIME_KEEP]):
        if base.is_dir() and not base.is_symlink():
            for directory, dirs, _ in os.walk(base, followlinks=False):
                dirs[:] = [n for n in dirs if n != 'models' and not (Path(directory) / n).is_symlink()]
                if '__pycache__' in dirs:
                    cache = Path(directory) / '__pycache__'
                    for path in list(cache.iterdir()):
                        source = cache.parent / (path.name.split('.cpython-', 1)[0] + '.py')
                        if path.is_file() and not path.is_symlink() and path.suffix == '.pyc' and source.is_file():
                            remove(path, base)
                        else:
                            report['retained_bytecode'].append(str(path))
                    if apply and not any(cache.iterdir()):
                        cache.rmdir()
                    dirs.remove('__pycache__')
    if system_caches:
        caches = [Path(p) for p in ('/root/.cache/pip', '/root/.cache/uv', '/root/.cache/torch/inductor', '/root/.cache/torch/torch_extensions', '/root/.cache/matplotlib', '/root/.cache/YAPF', '/root/.triton/cache', '/root/.nv/ComputeCache', '/root/.npm/_cacache', '/var/cache/apt/archives', '/var/lib/apt/lists')]
        for cache in caches:
            clear(cache)
        temporary = Path('/tmp')
        for path in list(temporary.iterdir()):
            if path.name.startswith(('pip-', 'tmpxft_', 'torchinductor_', 'node-compile-cache', 'comfyui-logs')) or path.name in {'plugin-uploads', 'uploads', 'zealman-compare-upload'}:
                remove(path, temporary)
        packages = Path('/root/miniconda3/pkgs')
        if packages.is_dir():
            for path in packages.iterdir():
                if path.name.endswith(('.conda', '.tar.bz2')):
                    remove(path, packages)
    if apply:
        for name, digest in protected.items():
            if not Path(name).is_file() or hashlib.sha256(Path(name).read_bytes()).hexdigest() != digest:
                raise RuntimeError('受保护配置发生变化：' + name)
        if auth_fingerprint(image_db) != auth_before:
            raise RuntimeError('API Key 配置发生变化')
    report.update(finished_at=time.time(), free_after=shutil.disk_usage(root).free,
                  protected_config_files=len(protected), auth_preserved=True)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', default='/root/minimax-node')
    parser.add_argument('--comfy', default='/root/minimax-comfy')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--system-caches', action='store_true')
    parser.add_argument('--report', required=True)
    args = parser.parse_args()
    if args.apply:
        import psutil
        active = []
        for process in psutil.process_iter(['pid', 'cmdline']):
            command = process.info.get('cmdline') or []
            if process.pid == os.getpid():
                continue
            if any(value in {'app.server', 'app.public_server', str(Path(args.comfy) / 'main.py')} for value in command):
                active.append(process.pid)
        if active:
            raise RuntimeError('请先停止生成服务及 API：' + str(active))
    report = prepare_image(args.root, args.comfy, apply=args.apply, system_caches=args.system_caches)
    path = Path(args.report);path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'targets'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
