"""构建只能由桌面源码生成副本，旧页面不能反向覆盖新功能。"""
import hashlib
import json
import shutil
from pathlib import Path

from scripts.sync_browser_workbench import sync

ROOT = Path(__file__).resolve().parents[1]


def test_served_http_queues_match_canonical_source_and_manifest():
    """实际服务目录也必须保留 HTTP 修复，不能仅在桌面源码通过行为回归。"""
    canonical = (ROOT/'desktop-workbench/src/submission-queue.js').read_text(encoding='utf-8')
    manifest = json.loads((ROOT/'web/studio/manifest.json').read_text(encoding='utf-8'))
    for relative in ('submission-queue.js', 'studio/submission-queue.js',
                     'clone-center/submission-queue.js', 'image-studio/submission-queue.js'):
        path = ROOT/'web'/relative
        assert path.read_text(encoding='utf-8') == canonical, relative
        assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest[relative], relative


def test_old_web_and_embedded_copies_are_repaired_without_changing_source(tmp_path):
    shutil.copytree(ROOT/'desktop-workbench/src', tmp_path/'desktop-workbench/src')
    shutil.copy2(ROOT/'desktop-workbench/package.json', tmp_path/'desktop-workbench/package.json')
    document = 'API文档-局域网调用.md'
    shutil.copy2(ROOT/document, tmp_path/document)
    (tmp_path/'scripts').mkdir()
    shutil.copy2(ROOT/'scripts/shot-dependencies.json',tmp_path/'scripts/shot-dependencies.json')
    shutil.copy2(ROOT/'scripts/workflow-model-catalog.json',tmp_path/'scripts/workflow-model-catalog.json')
    source = tmp_path/'desktop-workbench/src'
    canonical = (source/'submission-queue.js').read_bytes()
    (tmp_path/'web').mkdir()
    (tmp_path/'web/submission-queue.js').write_text('old web queue', encoding='utf-8')
    (source/'clone-center/submission-queue.js').write_text('old embedded queue', encoding='utf-8')
    changed = sync(tmp_path, check=True)
    assert 'desktop-workbench/src/clone-center/submission-queue.js' in [p.replace('\\', '/') for p in changed]
    assert (source/'clone-center/submission-queue.js').read_text() == 'old embedded queue'
    sync(tmp_path)
    assert (source/'submission-queue.js').read_bytes() == canonical
    for path in (source/'agent-api.md', tmp_path/'web/studio/agent-api.md'):
        assert path.read_text(encoding='utf-8') == (tmp_path/document).read_text(encoding='utf-8')
    for relative in ('desktop-workbench/src/clone-center/submission-queue.js',
                     'web/submission-queue.js', 'web/clone-center/submission-queue.js',
                     'web/image-studio/submission-queue.js'):
        # 浏览器产物统一 LF；桌面源文件可由 Git 检出为 CRLF。
        assert (tmp_path/relative).read_bytes().replace(b"\r\n", b"\n") == canonical.replace(b"\r\n", b"\n")
    manifest = json.loads((tmp_path/'web/studio/manifest.json').read_text())
    assert all(hashlib.sha256((tmp_path/'web'/name).read_bytes()).hexdigest() == expected
               for name, expected in manifest.items())
    assert sync(tmp_path, check=True) == []
    # 后续递增应用版本时，三个页面版本位置须随同步自动更新。
    metadata = tmp_path/'desktop-workbench/package.json'
    package = json.loads(metadata.read_text(encoding='utf-8'))
    package['version'] = '0.4.999'
    metadata.write_text(json.dumps(package), encoding='utf-8')
    sync(tmp_path)
    for page in ('desktop-workbench/src/index.html', 'web/index.html'):
        document = (tmp_path/page).read_text(encoding='utf-8')
        assert '<span class="brand-version">v0.4.999</span' in document
        assert '当前版本 0.4.999' in document
        assert '桌面端 0.4.999 · Windows x64' in document
    assert sync(tmp_path, check=True) == []


def test_served_http_queues_match_canonical_source_and_manifest():
    """实际服务目录也必须保留 HTTP 修复，不能仅在桌面源码通过行为回归。"""
    canonical = (ROOT/'desktop-workbench/src/submission-queue.js').read_text(encoding='utf-8')
    manifest = json.loads((ROOT/'web/studio/manifest.json').read_text(encoding='utf-8'))
    for relative in ('submission-queue.js', 'studio/submission-queue.js',
                     'clone-center/submission-queue.js', 'image-studio/submission-queue.js'):
        path = ROOT/'web'/relative
        assert path.read_text(encoding='utf-8') == canonical, relative
        assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest[relative], relative
