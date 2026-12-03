"""从桌面界面唯一源生成可独立部署的浏览器资源；--check 检查同步状态。"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
FILES = (
    'api-catalog.js', 'api-catalog.css',
    'local-assistant.js', 'local-assistant.css', 'local-assistant-downloads.js',
    'video-source-editor.js', 'video-source-editor.css', 'clone-center/clip-timeline.js',
    'compute-pool.js', 'compute-pool.css',
    'lan-settings.js', 'lan-settings.css', 'lan-template.js', 'lan-client.js', 'lan-native.js', 'upload-cache-settings.css',
    'cluster-settings.js', 'cluster-settings.css',
    'image-download.js',
    'video-comparison.js', 'video-comparison-dialog.js', 'video-comparison.css',
    'clone-toolbar.js', 'clone-toolbar.css',
    'works-batch.js', 'works-batch.css', 'work-card.js', 'work-card.css', 'works-ratings.js', 'works-inspector.js',
    'cloud-mode/index.html', 'cloud-mode/main.js', 'cloud-mode/style.css', 'cloud-mode/browser-views.js', 'cloud-mode/browser.css',
    'mobile.css', 'page-layout.css', 'viewport.js',
    'assets.js', 'reference-image.js', 'assistant-chat.js', 'assistant-providers.js', 'cloud-h3.js', 'cloud-scope.js', 'compute-node.js', 'cloud-errors.css', 'cloud-error-zh.js', 'remote-tasks.js',
    'generation-api.js', 'generation-api.css', 'depth-tool.js', 'depth-tool.css', 'demo-runtime.js', 'preview-video-controls.js', 'image-video-import.js', 'generation-eta.js', 'generation-service.js', 'service-endpoint.js', 'task-time.js', 'motion.css', 'motion.js', 'text-selection.css',
    'performance.js', 'status-refresh.js', 'acceleration-status.js', 'platform-api.js', 'platform-mode.css', 'prompt-format.js', 'media-upload.js',
    'qwen-key-settings.js', 'references.js', 'references.css', 'resolution-selectors.js', 'submission-queue.js', 'task-cleanup.js',
    'upscale-records.js', 'upscale-settings.js', 'external-model-settings.js', 'external-model-settings.css', 'workflow-center.js', 'workflow-center.css', 'workflow-picker.js', 'workflow-picker.css', 'workflow-guides.js', 'workflow-examples.js', 'workflow-choices.js',
    'interval-editor.js', 'interval-editor.css', 'interval-creation.js', 'batch-tasks.js', 'batch-tasks.css', 'batch-draft-store.js', 'batch-assistant.js', 'batch-documents.js', 'batch-execution.js',
    'interval-plan.js', 'interval-submission.js', 'shot-detection.js', 'shot-model.js', 'shot-model-worker.js', 'shot-model-manifest.js', 'interval-timeline.js',
    'clone-center/cloud-source-prompt.js', 'clone-center/native-materials.js', 'clone-center/material-template.js', 'clone-center/comparison.js',
    'clone-center/cloud-video.js', 'clone-center/browser-clip.js', 'clone-center/browser-clip-worker.js',
    'clone-center/vendor/mediabunny.js', 'clone-center/vendor/LICENSE',
)


def desktop_document(root: Path = ROOT) -> str:
    version = json.loads((root / 'desktop-workbench/package.json').read_text(encoding='utf-8'))['version']
    document = (root / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
    # 页面标题、更新设置、关于页面统一跟随应用版本，不再逐处手工维护。
    for pattern, replacement in (
        (r'(<span class="brand-version">)v[^<]*', lambda m: m[1] + 'v' + version),
        (r'(<strong class="update-version">)当前版本[^<]*', lambda m: m[1] + '当前版本 ' + version),
        (r'(<p class="subtitle">)桌面端 [0-9.]+ · Windows x64', lambda m: m[1] + '桌面端 ' + version + ' · Windows x64'),
    ):
        document, count = re.subn(pattern, replacement, document)
        if count != 1:
            raise ValueError('工作台版本显示位置已变化，请更新版本同步规则')
    return document


def workflow_catalog(root: Path) -> bytes:
    from app.workflow_center import with_reference_limits, workflow_choice
    from app.workflow_labels import localize_catalog

    catalog = localize_catalog(json.loads((root / 'scripts/workflow-model-catalog.json').read_text(encoding='utf-8')))
    rows = [workflow_choice(with_reference_limits(row)) for row in catalog['presets']
            if row['type'] in {'图片', '视频'} and not row.get('nsfw')]
    data = {'defaults': {'图片': '', '视频': ''}, 'workflows': rows}
    return ('// 由 scripts/sync_browser_workbench.py 从工作流预设生成。\n'
            'export const bundledWorkflowCatalog = ' + json.dumps(data, ensure_ascii=False, indent=2) + ';\n').encode('utf-8')


def desktop_outputs(root: Path = ROOT) -> dict[Path, bytes]:
    source = root / 'desktop-workbench/src'
    data = {source / folder / name: (source / name).read_bytes()
            for folder in ('clone-center', 'image-studio')
            for name in ('media-upload.js', 'submission-queue.js', 'cloud-error-zh.js', 'viewport.js', 'lan-client.js')}
    data[source / 'clone-center/references.js'] = (source / 'references.js').read_bytes()
    data[source / 'clone-center/references.css'] = (source / 'references.css').read_bytes()
    for name in ('references.js', 'references.css'):
        data[source / 'image-studio' / name] = (source / name).read_bytes()
    from scripts.shot_dependencies import load_manifest,client_manifest
    data[source/'shot-model-manifest.js']=client_manifest(load_manifest(root))
    data[source / 'image-studio/task-time.js'] = (source / 'task-time.js').read_bytes()
    data[source / 'agent-api.md'] = (root / 'API文档-局域网调用.md').read_text(encoding='utf-8').encode('utf-8')
    data[source / 'index.html'] = desktop_document(root).encode('utf-8')
    data[source / 'workflow-catalog.js'] = workflow_catalog(root)
    return data


def outputs(root: Path = ROOT) -> dict[Path, bytes]:
    source = root / 'desktop-workbench/src'
    web = root / 'web'
    from scripts.shot_dependencies import load_manifest,client_manifest
    generated=client_manifest(load_manifest(root))
    data = {web / 'studio' / name: generated if name=='shot-model-manifest.js' else (source / name).read_text(encoding='utf-8').encode('utf-8') for name in FILES}
    data[web / 'studio/agent-api.md'] = (root / 'API文档-局域网调用.md').read_text(encoding='utf-8').encode('utf-8')
    data[web / 'studio/workflow-catalog.js'] = data[web / 'workflow-catalog.js'] = workflow_catalog(root)
    for path in (source / 'vendor/batch-documents').iterdir():
        if path.is_file():
            for directory in (web,web/'studio'):
                data[directory/'vendor/batch-documents'/path.name]=path.read_bytes()
    for name in ('local-assistant.js','local-assistant.css','local-assistant-downloads.js','batch-draft-store.js','batch-assistant.js','batch-documents.js','batch-execution.js','assistant-providers.js','workflow-picker.js','workflow-picker.css','workflow-guides.js','workflow-examples.js','workflow-choices.js'):
        data[web/name]=(source/name).read_bytes()
    for path in (source / 'companions').iterdir():
        data[web / 'studio/companions' / path.name] = path.read_bytes()
    for path in (source/'workflow-guide-assets').iterdir():
        if path.is_file():
            for directory in (web,web/'studio'):
                data[directory/'workflow-guide-assets'/path.name]=path.read_bytes()
    # 所有创作页以桌面源码为准，防止构建时旧 Web 副本反向覆盖新功能。
    for folder in ('clone-center', 'image-studio', 'ai-set'):
        for path in sorted((source / folder).rglob('*')):
            if path.is_file() and not any(part in ('__pycache__', 'node_modules') for part in path.parts):
                data[web / folder / path.relative_to(source / folder)] = path.read_bytes()
    for name in ('generation-api.js', 'generation-api.css', 'generation-eta.js', 'generation-service.js', 'service-endpoint.js', 'task-time.js', 'submission-queue.js',
                 'resolution-selectors.js', 'reference-image.js', 'lan-client.js', 'motion.js', 'motion.css', 'text-selection.css', 'cloud-error-zh.js', 'interval-editor.js', 'interval-editor.css', 'batch-tasks.js', 'batch-tasks.css', 'references.js', 'interval-plan.js', 'interval-submission.js', 'shot-detection.js', 'shot-model.js', 'shot-model-worker.js', 'shot-model-manifest.js', 'interval-timeline.js', 'media-upload.js'):
        data[web / name] = generated if name=='shot-model-manifest.js' else (source / name).read_bytes()
    for name in ('clone-center','image-studio'):
        data[web / name / 'viewport.js'] = (source / 'viewport.js').read_bytes()
        data[web / name / 'lan-client.js'] = (source / 'lan-client.js').read_bytes()
        data[web / name / 'media-upload.js'] = (source / 'media-upload.js').read_text(encoding='utf-8').encode('utf-8')
        data[web / name / 'submission-queue.js'] = (source / 'submission-queue.js').read_text(encoding='utf-8').encode('utf-8')
        data[web / name / 'cloud-error-zh.js'] = (source / 'cloud-error-zh.js').read_text(encoding='utf-8').encode('utf-8')
    data[web / 'image-studio/task-time.js'] = (source / 'task-time.js').read_bytes()
    data[web / 'clone-center/references.js'] = (source / 'references.js').read_bytes()
    data[web / 'clone-center/references.css'] = (source / 'references.css').read_bytes()
    for name in ('references.js', 'references.css'):
        data[web / 'image-studio' / name] = (source / name).read_bytes()
    # 浏览器裁切运行依赖必须进入静态校验清单，公开版不能漏带。
    for name in ('task-time.js','clone-center/browser-clip.js','clone-center/vendor/mediabunny.js',
                 'clone-center/vendor/LICENSE','clone-center/vendor/README.md'):
        data[web / name] = (source / name).read_bytes()
    version = json.loads((root/'desktop-workbench/package.json').read_text(encoding='utf-8'))['version']
    data[web/'studio/version.json'] = (json.dumps({'version':version})+'\n').encode()
    document = desktop_document(root)
    document = document.replace('<head>', '<head><base href="/assets/studio/">', 1)
    document = document.replace('</head>', f'<link rel="stylesheet" href="/assets/desktop-browser.css?v={version}"></head>', 1)
    document = document.replace('<body>', '<body data-browser-workbench="true">', 1)
    document, replaced = re.subn(
        r'  <script type="module" src="\./demo-runtime\.js(?:\?[^"<>]*)?"></script>',
        f'  <script type="module" src="/assets/desktop-bridge.js?v={version}"></script>',
        document,
    )
    if replaced != 1:
        raise ValueError('桌面页面启动入口变化，请更新浏览器同步规则')
    document = re.sub(r'  <script type="module" src="\./updater-ui\.js(?:\?[^"<>]*)?"></script>','',document)
    data[web / 'index.html'] = document.encode('utf-8')
    manifest = {str(path.relative_to(web)).replace('\\', '/'): hashlib.sha256(content).hexdigest()
                for path, content in sorted(data.items())}
    data[web / 'studio/manifest.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    return data


def sync(root: Path = ROOT, *, check: bool = False) -> list[str]:
    changed = []
    for path, content in {**desktop_outputs(root), **outputs(root)}.items():
        if path.exists() and path.read_bytes() == content:
            continue
        changed.append(str(path.relative_to(root)))
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    changes = sync(check=args.check)
    if changes:
        print(('Out of sync: ' if args.check else 'Updated: ') + ', '.join(changes))
    raise SystemExit(1 if args.check and changes else 0)
