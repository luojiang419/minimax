"""为浏览器模块图使用同一个内容版本，避免升级后混用旧依赖。"""
import hashlib
from pathlib import Path


def asset_prefix(web: Path) -> str:
    digest = hashlib.sha256()
    for name in ('studio/manifest.json', 'desktop-bridge.js'):
        path = web / name
        if path.is_file():
            digest.update(name.encode())
            digest.update(path.read_bytes())
    return '/assets/releases/' + digest.hexdigest()[:20]


def entry_html(web: Path, prefix: str) -> str:
    return (web / 'index.html').read_text(encoding='utf-8').replace('/assets/', prefix + '/')
