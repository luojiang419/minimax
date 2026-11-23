"""以已验证源码快照制作不含个人配置、模型和运行环境的公开发行包。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git_bytes(ref: str, name: str) -> bytes:
    return subprocess.check_output(['git','show',f'{ref}:{name}'],cwd=ROOT)


def build(target: Path, *, ref='7a4cb92', snapshot: Path | None = None) -> dict:
    if target.exists():
        raise ValueError('发行目录已存在，请使用新的目录，禁止复用旧暂存文件')
    target.mkdir(parents=True)
    names=subprocess.check_output(['git','ls-tree','-r','--name-only',ref],cwd=ROOT,text=True).splitlines()
    prefixes=('app/','web/','comfy_extensions/','node_monitor/','desktop-workbench/src-tauri/prompts/',
              'third_party/h3-fun-control/','third_party/video-depth-anything/','third_party/birefnet/')
    root_files={'requirements.txt','requirements-node.txt','requirements-image.txt'}
    script_files={'scripts/h3-dependencies.json','scripts/clone-models.json','scripts/clone-depth-runtime.json',
                  'scripts/qwen21-background-model.json','scripts/qwen21-background-dependencies.json'}
    for name in names:
        if not (name.startswith(prefixes) or name in root_files|script_files):continue
        if name.startswith('web/image-studio/'):continue
        path=target/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(git_bytes(ref,name))
    # Linux 运行适配来自已运行验证的节点源码，配置/输出从不进入快照。
    if snapshot:
        shutil.copytree(snapshot/'app',target/'app',dirs_exist_ok=True)
        shutil.copytree(snapshot/'model-notices',target/'model-notices')
        for name in ['aftermidnight-README.md','heretic-README.md','naughtytimes-README.md']:
            (target/'model-notices'/name).unlink(missing_ok=True)
    # Linux 快照只提供运行适配，完整设置与实例管理会话必须采用已验收的新版本。
    for name in ['app/browser_workbench.py','app/browser_settings.py','app/public_settings.py']:
        (target/name).write_bytes(git_bytes(ref,name))
    for name in ['app/public_release.py','app/public_server.py','app/clone_materials.py',
                 'web/public-setup.html','web/public-release.js']:
        shutil.copyfile(ROOT/name,target/name)
    # 在 Linux 版本原文件上增补公开功能开关，保留其已有媒体/路径适配。
    server=target/'app/server.py'
    text=server.read_text(encoding='utf-8')
    text=text.replace('from .prompt_optimizer import load_assistant_providers, optimize_preferred_prompt',
        'from .prompt_optimizer import load_assistant_providers, optimize_preferred_prompt\nfrom .public_release import enabled as public_release_enabled')
    text=text.replace("if media_type != 'video':", "if media_type != 'video' and image_studio is not None:")
    text=text.replace('extra = bind_legacy_listeners(image_studio.keys)', 'extra = bind_legacy_listeners(image_studio.keys) if image_studio is not None else []')
    text=text.replace('image_studio = install_image_routes(app, jobs)', 'image_studio = None if public_release_enabled() else install_image_routes(app, jobs)')
    server.write_text(text,encoding='utf-8')
    depth=target/'app/clone_depth_runtime.py'
    text=depth.read_text(encoding='utf-8')
    needle='    if model not in DEPTH_MODELS:\n        raise ValueError("深度模型无效")'
    if needle not in text:raise ValueError('Linux 深度运行时入口变化，必须重新核对公开版限制')
    text=text.replace(needle,needle+"\n    from .public_release import enabled as public_release_enabled\n    if model == 'base' and public_release_enabled(root):\n        raise ValueError('公开版不提供非商业授权的 Base 深度模型，请使用 Small 模型')")
    depth.write_text(text,encoding='utf-8')
    deployment=target/'deployment';deployment.mkdir()
    shutil.copytree(ROOT/'deploy/compute-node/runtime',deployment,dirs_exist_ok=True)
    for name in ['gateway.cjs','platform-origin.cjs','start-node.sh']:
        shutil.copyfile(ROOT/'deploy/compute-node'/name,deployment/name)
    clone_page=target/'web/clone-center/index.html'
    text=clone_page.read_text(encoding='utf-8').replace('配置 AI 助手后自动优化；未配置时使用默认克隆模板。',
        '使用你自己的 AI 助手优化克隆指令，首次使用请先在实例设置中完成配置。')
    clone_page.write_text(text,encoding='utf-8')
    document=(target/'web/index.html').read_text(encoding='utf-8')
    document=document.replace('</body>','<script type="module" src="/assets/public-release.js"></script></body>')
    (target/'web/index.html').write_text(document,encoding='utf-8')
    manifest_path=target/'web/studio/manifest.json'
    if manifest_path.exists():
        manifest=json.loads(manifest_path.read_text())
        for name in ['index.html','public-setup.html','public-release.js']:
            manifest[name]=hashlib.sha256((target/'web'/name).read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    shutil.copytree(ROOT/'public-release',target,dirs_exist_ok=True)
    shutil.copyfile(ROOT/'deploy/compute-node/public_image.py',target/'deployment/public_image.py')
    (target/'requirements-node.txt').write_text('-r requirements.txt\ncryptography>=44.0,<50\n',encoding='utf-8')
    tests=target/'tests';tests.mkdir()
    for name in ['test_public_release.py','test_public_image_redaction.py','test_compute_node_platform_origin.cjs']:
        text=(ROOT/'tests'/name).read_text(encoding='utf-8')
        text=text.replace("'deploy/compute-node/public_image.py'","'deployment/public_image.py'")
        text=text.replace('../deploy/compute-node/platform-origin.cjs','../deployment/platform-origin.cjs')
        (tests/name).write_text(text,encoding='utf-8')
    (target/'requirements-dev.txt').write_text('pytest>=8,<10\nhttpx>=0.27,<1\n',encoding='utf-8')
    config=target/'config';config.mkdir(exist_ok=True)
    (config/'public-release.example.json').write_text(json.dumps({'brand':'诗影 AI 工作台','edition':'video-clone',
        'model':'MiniMax H3','assistant':'deepseek-flash','privateTelemetry':False},ensure_ascii=False,indent=2),encoding='utf-8')
    excluded=[]
    for path in target.rglob('*'):
        if not path.is_file():continue
        if path.suffix.lower() in {'.safetensors','.gguf','.pth','.pt','.onnx','.sqlite3','.mp4','.mov'}:
            excluded.append(str(path.relative_to(target)))
        if path.name in {'assistant-node.key','assistant-providers.json','node-reporter.json','public-owner.json','node-env.json'}:
            excluded.append(str(path.relative_to(target)))
    if excluded:raise ValueError('发行目录出现禁止文件：'+','.join(excluded))
    for path in target.rglob('*'):
        if path.is_file() and path.suffix.lower() in {'.py','.js','.cjs','.html','.css','.json','.sh','.ini','.md','.txt','.svg','.yml','.yaml'}:
            path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n'))
    init=target/'app/__init__.py'
    if not init.read_bytes().strip():init.write_bytes(b'')
    if manifest_path.exists():
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest={name:hashlib.sha256((target/'web'/name).read_bytes()).hexdigest()
                  for name in manifest if (target/'web'/name).is_file() and name!='studio/manifest.json'}
        manifest_path.write_bytes((json.dumps(manifest,indent=2)+'\n').encode('utf-8'))
    hashes={p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(target.rglob('*')) if p.is_file()}
    receipt={'brand':'诗影 AI 工作台','edition':'video-clone','base_commit':ref,'files':hashes,
             'contains_models':False,'contains_private_config':False,'contains_runtime':False}
    (target/'release-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    archive=Path(str(target)+'.zip')
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as output:
        for path in sorted(target.rglob('*')):
            if path.is_file():output.write(path,arcname=path.relative_to(target))
    return {'directory':str(target),'archive':str(archive),'files':len(hashes),'size':archive.stat().st_size,
            'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--snapshot',type=Path)
    parser.add_argument('--ref',default='7a4cb92')
    args=parser.parse_args()
    print(json.dumps(build(args.output,ref=args.ref,snapshot=args.snapshot),ensure_ascii=False))
