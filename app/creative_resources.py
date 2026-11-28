"""局部编辑和 AI 片场的固定魔塔资源；按需校验，完整后免联网。"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

from .clone_depth_runtime import download_verified, safe_extract
from .process_lock import InterProcessLock

MANIFEST = 'scripts/creative-tools-resources.json'
REPO = 'jiangjiang419/minimaxh3'
SAM_FILES = {'config.json', 'model.safetensors', 'preprocessor_config.json', 'LICENSE', 'NOTICE'}
WEB_PREFIXES = ('ai-set/', 'image-studio/atlas/')
_verified = {}


def matches(path: Path, digest: str, *, text_newlines=False) -> bool:
    try:
        stat = path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        key = (str(path.resolve()), text_newlines)
        if _verified.get(key) == (stamp, digest):
            return True
        with path.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        if actual != digest:
            if not text_newlines or hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest() != digest:
                return False
        _verified[key] = (stamp, digest)
        return True
    except OSError:
        return False


def load_manifest(root: Path) -> dict:
    data = json.loads((Path(root) / MANIFEST).read_text(encoding='utf-8'))
    if (data.get('schema') != 1 or data.get('feature') != 'creative-tools'
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', data.get('version', ''))
            or set(data.get('resources', {})) != {'sam', 'web'}):
        raise ValueError('局部编辑与片场资源清单不完整')
    if data.get('shared', {}).get('sam_python') != 'scripts/qwen21-background-dependencies.json':
        raise ValueError('SAM Python 依赖必须复用已验证完整快照')
    for name, spec in data['resources'].items():
        if (not isinstance(spec.get('size'), int) or spec['size'] <= 0
                or not re.fullmatch(r'[0-9a-f]{64}', spec.get('sha256', '')) or not spec.get('files')):
            raise ValueError('创作资源缺少大小、SHA-256 或完整文件快照')
        version = spec.get('version', data['version'])
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', version):
            raise ValueError('创作资源版本非法')
        prefix = f'https://modelscope.cn/models/{REPO}/resolve/master/h3-deps/{version}/'
        if not spec.get('urls') or any(not url.startswith(prefix) or not re.fullmatch(r'[A-Za-z0-9._-]+\.zip', url[len(prefix):]) for url in spec['urls']):
            raise ValueError('创作资源必须来自固定版本魔塔地址')
        for path, digest in spec['files'].items():
            if (PurePosixPath(path).is_absolute() or any(part in {'', '.', '..'} for part in path.split('/'))
                    or ':' in path or '\\' in path or not re.fullmatch(r'[0-9a-f]{64}', digest)
                    or (name == 'web' and not path.startswith(WEB_PREFIXES))):
                raise ValueError('创作资源文件路径或摘要非法')
        if name == 'sam' and set(spec['files']) != SAM_FILES:
            raise ValueError('自动蒙版模型快照不完整')
        if name == 'sam' and spec.get('source') != {'repo': 'facebook/sam-vit-base', 'revision': '70c1a07f894ebb5b307fd9eaaee97b9dfc16068f'}:
            raise ValueError('SAM 模型必须使用已验证官方版本')
        if name == 'web' and not {'ai-set/index.html', 'ai-set/workbench.js', 'ai-set/three.js',
                                  'ai-set/program-runtime.wasm', 'ai-set/program-runtime.json',
                                  'ai-set/NOTICE', 'ai-set/LICENSE-SHIYIN-AI',
                                  'image-studio/atlas/index.html', 'image-studio/atlas/mask-editor.js',
                                  'image-studio/atlas/LICENSE-SHIYIN-AI'} <= spec['files'].keys():
            raise ValueError('片场或局部编辑 Web 资源不完整')
    return data


def valid_tree(target: Path, spec: dict) -> bool:
    return all(matches(target / name, digest, text_newlines=spec.get('normalize_text_newlines', False) and not name.endswith('.wasm'))
               for name, digest in spec['files'].items())


def _install(root: Path, name: str, target: Path, manifest: dict, emit) -> Path:
    spec = manifest['resources'][name]
    runtime = root / 'outputs/runtime/creative-tools'
    runtime.mkdir(parents=True, exist_ok=True)
    with InterProcessLock(runtime / f'{name}.lock', 1800):
        if valid_tree(target, spec):
            return target
        emit(0, '正在从魔塔补齐' + ('自动蒙版模型' if name == 'sam' else '片场与局部编辑资源'))
        cache = runtime / spec.get('version', manifest['version']) / f'{name}.zip'
        archive = download_verified(spec['urls'], cache, spec, emit)
        with tempfile.TemporaryDirectory(prefix=f'{name}-install-', dir=runtime) as folder:
            staging = Path(folder)
            safe_extract(archive, staging, emit, lambda: False)
            if not valid_tree(staging, spec):
                raise ValueError('创作资源逐文件校验失败，尚未安装')
            for relative, digest in spec['files'].items():
                destination = target / relative
                if not destination.resolve().is_relative_to(target.resolve()):
                    raise ValueError('创作资源安装路径越界')
                if matches(destination, digest, text_newlines=spec.get('normalize_text_newlines', False) and not relative.endswith('.wasm')):
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                temporary = destination.with_name(destination.name + '.creative-installing')
                shutil.copyfile(staging / relative, temporary)
                temporary.replace(destination)
        emit(100, '创作资源已就绪')
    return target


def sam_path(root: Path, download=False, emit=lambda *_: None) -> Path:
    root = Path(root)
    manifest = load_manifest(root)
    spec = manifest['resources']['sam']
    target = root / 'models/atlas/sam-vit-base' / spec.get('version', manifest['version'])
    if valid_tree(target, spec):
        return target
    # 只读复用已缓存的原版权重，任何情况下不再向 HF 发起下载。
    if download:
        with InterProcessLock(root / 'outputs/runtime/creative-tools-sam-reuse.lock', 1800):
            for name, digest in spec['files'].items():
                destination = target / name
                if matches(destination, digest):
                    continue
                source = root / 'third_party/sam' / name if name in {'LICENSE', 'NOTICE'} else None
                if source is None:
                    try:
                        cached = importlib.import_module('huggingface_hub').try_to_load_from_cache(
                            repo_id=spec['source']['repo'], filename=name, revision=spec['source']['revision'])
                        source = Path(cached) if isinstance(cached, str) else None
                    except (ImportError, OSError):
                        source = None
                license_text = name in {'LICENSE', 'NOTICE'}
                if source is not None and matches(source, digest, text_newlines=license_text):
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    temporary = destination.with_name(destination.name + '.creative-installing')
                    if license_text:
                        temporary.write_bytes(source.read_bytes().replace(b'\r\n', b'\n'))
                    else:
                        shutil.copyfile(source, temporary)
                    temporary.replace(destination)
        return _install(root, 'sam', target, manifest, emit)
    raise FileNotFoundError('自动蒙版模型未就绪，使用时将从魔塔自动补齐')


def prepare_web(root: Path, web_root: Path, emit=lambda *_: None) -> Path:
    return _install(Path(root), 'web', Path(web_root), load_manifest(root), emit)


def install_web_recovery(app, root: Path, web_root: Path):
    """请求入口懒检查；正常资源免联网，缺失/损坏后先恢复再返回页面。"""
    if getattr(app.state, 'creative_web_recovery', False):
        return
    app.state.creative_web_recovery = True
    pattern = re.compile(r'^/(?:assets/(?:releases/[0-9a-f]{20}/)?)?((?:ai-set|image-studio/atlas)/.*)$')

    @app.middleware('http')
    async def recover_creative_web(request, call_next):
        found = pattern.fullmatch(request.url.path)
        if found and request.method in {'GET', 'HEAD'}:
            relative = found[1]
            # 只检查/恢复清单中资源，未知路径仍按原静态服务返回 404。
            manifest = load_manifest(root)
            spec = manifest['resources']['web']
            if relative in spec['files']:
                if relative.endswith('.html') or not matches(Path(web_root) / relative, spec['files'][relative],
                        text_newlines=spec.get('normalize_text_newlines', False) and not relative.endswith('.wasm')):
                    await asyncio.to_thread(prepare_web, root, web_root)
        return await call_next(request)
