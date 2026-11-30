"""生成供 0.4.200 完整工作台服务器使用的 Lite 适配源码包。"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[2]


def build(output):
    files=[ROOT/name for name in ('app/browser_workbench.py','app/lan_config.py','app/lan.py','app/server.py','app/lite_client_api.py',
                                  'requirements-lite-server.txt','scripts/setup_lite_render.py','scripts/lite_scene_worker.py')]
    files.extend(path for path in (ROOT/'web').rglob('*') if path.is_file() and '__pycache__' not in path.parts)
    files.extend([ROOT/'scripts/installer/lite-server-使用说明.txt'])
    manifest={path.relative_to(ROOT).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path,path.relative_to(ROOT).as_posix())
        archive.writestr('lite-server-files.json',json.dumps(manifest,ensure_ascii=False,indent=2))
    print(f'Lite 服务器适配包：{output}，{len(files)} 项，{output.stat().st_size} 字节')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'release/lite/MiniMax-Lite-Server-Adapter-0.4.200.zip')
    build(parser.parse_args().output)
