"""从正式工作台唯一源码生成云端网页与完整素材依赖，--check 验证同步。"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sync(root: Path = ROOT, *, check: bool = False) -> list[str]:
    source = root / 'desktop-workbench/src'
    destination = root / 'cloud_service/browser_web'
    spec = importlib.util.spec_from_file_location('workbench_browser_sync', root / 'scripts/sync_browser_workbench.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    outputs = {path.relative_to(root / 'web').as_posix(): content for path, content in module.outputs(root).items()}
    for name in ('cloud-browser-bridge.js', 'cloud-workbench.css', 'cloud-frame.js'):
        outputs['studio/' + name] = (source / name).read_bytes()
    outputs['desktop-browser.css'] = (root / 'web/desktop-browser.css').read_bytes()
    flag = '<script>window.MinimaxCloudPortal=true</script>'
    document = outputs['index.html'].decode('utf-8').replace('<head>', '<head>' + flag, 1)
    import re
    document = re.sub(r'/assets/desktop-bridge\.js[^"<>]*', '/assets/studio/cloud-browser-bridge.js', document)
    document = document.replace('</head>', '<link rel="stylesheet" href="/assets/studio/cloud-workbench.css"></head>', 1)
    document = document.replace('<div id="minimax-plan"', '<div hidden id="minimax-plan"', 1)
    outputs['index.html'] = document.encode()
    account = outputs['studio/cloud-mode/index.html'].decode('utf-8')
    account = account.replace('<head>', '<head>'+flag, 1).replace('</head>', '<link rel="stylesheet" href="./browser.css"></head>', 1).replace('<body>', '<body class="cloud-browser">', 1)
    outputs['studio/cloud-mode/index.html'] = account.encode()
    # 入口跳转及经典页都需要同源账号桥，不能只注入智能克隆首页。
    for name in list(outputs):
        if name.startswith('clone-center/') and name.endswith('.html'):
            frame = outputs[name].decode('utf-8').replace('<head>', '<head><script src="/assets/studio/cloud-frame.js"></script><link rel="stylesheet" href="/assets/studio/cloud-workbench.css">', 1)
            outputs[name] = frame.encode()
    for name, content in outputs.items():
        if Path(name).suffix in {'.js', '.mjs', '.html', '.css', '.json', '.txt', '.md', '.svg'}:
            outputs[name] = content.replace(b'\r\n', b'\n')
    outputs['manifest.json'] = (json.dumps({'sha256': {name: hashlib.sha256(data).hexdigest() for name, data in sorted(outputs.items())}}, indent=2)+'\n').encode()
    previous = json.loads((destination / 'manifest.json').read_text(encoding='utf-8')).get('sha256', {}) if (destination / 'manifest.json').exists() else {}
    changed = []
    for name, data in outputs.items():
        path = destination / name
        if path.exists() and path.read_bytes() == data:
            continue
        changed.append(str(path.relative_to(root)))
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    for name in previous.keys() - outputs.keys():
        path = (destination / name).resolve()
        if path.is_relative_to(destination.resolve()) and path.is_file():
            changed.append(str(path.relative_to(root)))
            if not check:
                path.unlink()
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    changed = sync(check=args.check)
    print(('Out of sync: ' if args.check else 'Updated: ') + str(len(changed)) if changed else 'Cloud browser assets in sync')
    raise SystemExit(int(args.check and bool(changed)))
