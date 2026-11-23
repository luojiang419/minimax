"""Linux独立的完整节点/后端兼容快照；不使用Windows兼容包。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import sysconfig
import tempfile
from pathlib import Path

from .process_lock import InterProcessLock


def python_overlay(root: Path, manifest: dict) -> Path | None:
    value = manifest.get('python_overlay')
    if not value:
        return None
    relative = Path(value)
    target = (root / relative).resolve()
    if relative.is_absolute() or '\\' in value or ':' in value or '..' in relative.parts or not target.is_relative_to((root/'outputs/runtime').resolve()) or target.name != 'site-packages':
        raise ValueError('Linux Python覆盖层路径非法')
    return target


def dependency_environment(root: Path, env: dict) -> dict:
    manifest = json.loads((root/'scripts/h3-linux-dependencies.json').read_text(encoding='utf-8'))
    overlay = python_overlay(root, manifest)
    if overlay is None:
        return dict(env)
    return {**env, 'PYTHONPATH': os.pathsep.join(dict.fromkeys([str(overlay), *filter(None, env.get('PYTHONPATH', '').split(os.pathsep))]))}


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def runtime_overlay_matches(root: Path, name: str, path: Path, expected: str) -> bool:
    """只接受启动器从已校验快照确定性生成的安全补丁和随应用发布的诊断节点。"""
    if name == 'custom_nodes/h3_generation_diagnostics/__init__.py':
        source = root / 'comfy_extensions/h3_generation_diagnostics/__init__.py'
        return source.is_file() and path.is_file() and path.read_bytes() == source.read_bytes()
    patches = {
        'comfy/comfy_extras/nodes_string.py': (
            'from minimax_input_safety import safe_format\n',
            'safe_format(f_string, values)', ('f_string.format(**values)',)),
        'custom_nodes/ComfyUI-KJNodes/nodes/model_optimization_nodes.py': (
            'from minimax_input_safety import load_snapshot\n',
            'snapshot = load_snapshot(f)',
            ('snapshot = pickle.load(f)', 'snapshot = _safe_load_cuda_snapshot(f)')),
    }
    if name not in patches or not path.is_file():
        return False
    prefix, replacement, originals = patches[name]
    try:
        text = path.read_bytes().decode('utf-8')
    except UnicodeDecodeError:
        return False
    if not text.startswith(prefix) or replacement not in text:
        return False
    text = text[len(prefix):]
    return any(hashlib.sha256(text.replace(replacement, original).encode('utf-8')).hexdigest() == expected
               for original in originals)


def dependency_plan(root: Path, comfy: Path, site: Path | None = None, *, python_root: Path | None = None) -> tuple[dict, dict]:
    manifest=json.loads((root/'scripts/h3-linux-dependencies.json').read_text(encoding='utf-8'))
    if manifest.get('schema')!=1 or manifest.get('platform')!='linux_x86_64':
        raise ValueError('Linux依赖清单平台或格式不匹配')
    site=site or Path(sysconfig.get_paths()['purelib'])
    sites=list(dict.fromkeys([site,*[Path(path) for path in sys.path if path.endswith('site-packages')]]))
    overlay = python_overlay(python_root or root, manifest)
    targets={}
    bundles=['nodes','backend']
    if manifest.get('portable_nodes'):bundles.append('portable_nodes')
    for bundle in bundles:
        missing=[]
        for name,expected in manifest[bundle]['files'].items():
            relative=Path(name)
            if relative.is_absolute() or '..' in relative.parts or '\\' in name or ':' in name:
                raise ValueError('依赖快照路径非法')
            if bundle in {'nodes','portable_nodes'} and name.startswith('custom_nodes/'):
                path=comfy/relative
            elif bundle=='backend' and name.startswith('comfy/'):
                path=comfy/Path(*relative.parts[1:])
            elif bundle=='backend' and name.startswith('python/'):
                suffix=Path(*relative.parts[1:])
                path=overlay/suffix if overlay else next((directory/suffix for directory in sites if (directory/suffix).is_file()),site/suffix)
            else:raise ValueError('依赖快照包含未知目录')
            if not path.is_file() or (digest(path)!=expected and not runtime_overlay_matches(root,name,path,expected)):
                allowed=([overlay] if overlay else sites) if name.startswith('python/') else [comfy]
                if not any(path.parent.resolve().is_relative_to(folder.resolve()) for folder in allowed):
                    raise ValueError('依赖目标不能通过目录符号链接写入管理目录之外')
                missing.append((name,path))
        if missing:targets[bundle]=missing
    return manifest,targets


def prepare_linux_dependencies(root: Path, comfy: Path, emit=lambda *_:None,
                               before_install=lambda:None, site: Path | None=None) -> bool:
    from .clone_depth_runtime import download_verified, safe_extract
    root,comfy=root.resolve(),comfy.resolve()
    with InterProcessLock(root/'outputs/runtime/linux-dependencies.lock',1200):
        manifest,targets=dependency_plan(root,comfy,site)
        if not targets:
            emit(100,'Linux节点与后端依赖已齐全');return False
        cache=root/'outputs/runtime/linux-dependencies'/manifest['version'];cache.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='verify-',dir=cache) as directory:
            stage=Path(directory)
            for bundle in targets:
                spec=manifest[bundle]
                archive=download_verified(spec['urls'],cache/(bundle+'.zip'),spec,emit)
                safe_extract(archive,stage/bundle,emit,lambda:False)
                for name,expected in spec['files'].items():
                    path=stage/bundle/name
                    if not path.is_file() or digest(path)!=expected:raise ValueError('Linux依赖逐文件校验失败')
            before_install()
            for bundle,files in targets.items():
                for name,target in files:
                    # 不跟随已有自定义节点/后端符号链接写入公共库。
                    target.parent.mkdir(parents=True,exist_ok=True)
                    temporary=target.with_name(target.name+'.dependency-new')
                    shutil.copyfile(stage/bundle/name,temporary);os.replace(temporary,target)
        emit(100,'Linux依赖已补齐');return True


def prefetch_linux_dependencies(root: Path,comfy: Path,cache_root: Path):
    from .clone_depth_runtime import download_verified, safe_extract
    manifest,targets=dependency_plan(root,comfy,python_root=cache_root)
    cache=cache_root/'outputs/runtime/linux-dependencies'/manifest['version'];cache.mkdir(parents=True,exist_ok=True)
    for bundle in targets:
        spec=manifest[bundle]
        archive=download_verified(spec['urls'],cache/(bundle+'.zip'),spec,lambda *_:None)
        with tempfile.TemporaryDirectory(dir=cache) as directory:
            stage=Path(directory);safe_extract(archive,stage,lambda *_:None,lambda:False)
            if any(not (stage/name).is_file() or digest(stage/name)!=expected for name,expected in spec['files'].items()):
                raise ValueError('Linux依赖下载快照校验失败')
