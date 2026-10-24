"""从共享云端页面生成独立浏览器入口，避免手工维护第二份界面。"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ('platform-api.js', 'cloud-error-zh.js', 'cloud-h3.js', 'cloud-scope.js',
         'clone-center/cloud-source-prompt.js', 'motion.js', 'motion.css',
         'cloud-mode/main.js', 'cloud-mode/style.css', 'cloud-mode/browser-views.js', 'cloud-mode/browser.css')


def sync(root: Path = ROOT, *, check: bool = False) -> list[str]:
    source = root / 'desktop-workbench/src'
    destination = root / 'cloud_service/browser_web'
    outputs = {name: (source / name).read_text(encoding='utf-8').encode('utf-8') for name in FILES}
    document = (source / 'cloud-mode/index.html').read_text(encoding='utf-8')
    document = document.replace('<head>', '<head><base href="/cloud-mode/"><script>window.MinimaxCloudPortal=true</script>', 1)
    document = document.replace('</head>', '<link rel="stylesheet" href="./browser.css"></head>', 1)
    document = document.replace('<body>', '<body class="cloud-browser">', 1)
    outputs['index.html'] = document.encode()
    outputs['manifest.json'] = (json.dumps({'sha256': {name: hashlib.sha256(data).hexdigest()
                                                     for name, data in outputs.items()}}, indent=2) + '\n').encode()
    changed = []
    for name, data in outputs.items():
        path = destination / name
        if path.exists() and path.read_bytes() == data:
            continue
        changed.append(str(path.relative_to(root)))
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    changed = sync(check=args.check)
    print(('Out of sync: ' if args.check else 'Updated: ') + ', '.join(changed) if changed else 'Cloud browser assets in sync')
    raise SystemExit(int(args.check and bool(changed)))
