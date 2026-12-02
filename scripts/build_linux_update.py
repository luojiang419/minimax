"""构建独立Linux完整应用升级包；不携带模型/环境/个人配置。"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.linux_updates import (
    REPO_PATH,
    UpdateEngine,
    managed_path,
    validate_manifest,
    version,
)

REQUIRED={'app/server.py','app/comfy_client.py','app/managed_service.py','app/h3_dependencies.py','app/h3_models.py','scripts/h3-models.json','app/linux_dependencies.py','app/linux_updates.py',
          'app/linux_update_api.py','deployment/run_service.py','deployment/linux_updater.py','scripts/h3-dependencies.json',
          'scripts/h3-linux-dependencies.json','web/index.html','web/server-updates.js','linux-version.json',
          'app/image_prompt_optimizer.py','third_party/qwen-image21/prompt_rewrite/system_prompt_t2i.txt',
          'third_party/qwen-image21/prompt_rewrite/system_prompt_edit.txt'}
REQUIRED.update({'scripts/shot-dependencies.json','scripts/shot_dependencies.py','web/shot-model.js','web/shot-model-worker.js',
                 'web/shot-model-manifest.js','web/studio/shot-model-manifest.js','web/clone-center/vendor/ort/ort.wasm.min.mjs','web/clone-center/vendor/ort/ort-wasm-simd-threaded.mjs'})
REQUIRED.update({'app/prompt_intent.py', 'app/prompt_rules/user-intent.json'})
H3_PROMPTS = tuple(f'app/prompt_rules/h3/{name}' for name in (
    'base-cn.txt', 'ref-cn.txt', 'director-cn.txt', 'clone-cn.txt',
))
REQUIRED.update(H3_PROMPTS)
REQUIRED.add('web/studio/status-refresh.js')
REQUIRED.add('web/studio/manifest.json')
REQUIRED.add('app/camera_guide.py')
REQUIRED.add('app/linux_assistant.py')
REQUIRED.update({'app/favorite_director.py','app/moss_runtime.py','app/moss_workflow.py','app/moss_dependencies.py','scripts/moss-dependencies.json','app/workflow_templates/moss.json','app/workflow_templates/moss-hd.json'})
REQUIRED.update({'app/workflow_templates/krea-v5.json','app/workflow_templates/zit.json'})
REQUIRED.update({'app/workflow_prompt_resources.py', 'app/moody_video.py', 'app/workflow_templates/moody-fps.json',
                 'comfy_extensions/minimax_moody_gpu/__init__.py',
                 'app/workflow_resources/manifest.json', 'app/workflow_resources/moodyKrea2PromptWriting_v10.txt',
                 'app/workflow_resources/moodyMinimaxH3Prompt_v10.txt', 'app/workflow_resources/moodyMossPromptWriting_v40.txt'})
REQUIRED.update({'app/workflow_center.py', 'app/workflow_recipes.py', 'app/workflow_runtime.py',
                 'app/workflow_dependencies.py', 'app/model_download_network.py', 'scripts/workflow-dependencies.json',
                 'scripts/workflow-model-catalog.json', 'app/workflow_templates/krea.json',
                 'app/workflow_templates/zit-i2i.json', 'app/workflow_templates/zib-zit.json'})
from scripts.audit_node_parity import required_payload
REQUIRED.update(required_payload())


def validate_dependencies(manifest):
    if manifest.get('schema')!=1 or manifest.get('platform')!='linux_x86_64' or not manifest.get('comfy_version') or not manifest.get('packages'):
        raise ValueError('Linux依赖清单缺少完整平台/后端/包兼容要求')
    for bundle,required in [
        ('nodes',{'custom_nodes/H3-Optimizations/__init__.py','custom_nodes/minimax_clone_depth_control/__init__.py','custom_nodes/ComfyUI-GGUF/__init__.py'}),
        ('backend',{'comfy/main.py','comfy/comfyui_version.py','comfy/comfy/text_encoders/qwen_image21.py','python/gguf/__init__.py'}),
    ]:
        spec=manifest[bundle]
        if not required.issubset(spec['files']):raise ValueError('Linux依赖必须是完整兼容快照：'+bundle)
        if not spec.get('urls') or not spec.get('sha256') or not spec.get('size'):raise ValueError('依赖下载信息不完整')
    if 'openjutsu' in manifest.get('features',[]):
        from app.linux_dependencies import python_overlay
        if manifest['comfy_version']!='0.43.0' or python_overlay(Path('/node'),manifest) is None:
            raise ValueError('新克隆Linux快照缺少匹配核心或独立Python覆盖层')
        required={'comfy/comfy/ldm/models/autoencoder.py','comfy/comfy/ldm/qwen_image21/cache.py'}
        if not required.issubset(manifest['backend']['files']):raise ValueError('新克隆完整核心文件缺失')
        nodes={f'custom_nodes/{name}/__init__.py' for name in ['comfyui-h3-oneclick-swap','ComfyUI-H3-FaceRefine','ComfyUI-MiniMaxH3-Context-Loop','ComfyUI-VideoHelperSuite']}
        if not nodes.issubset(manifest['nodes']['files']):raise ValueError('新克隆完整节点快照缺失')
    return manifest


def refresh_web_manifest(files):
    """入口缓存版本改写后，按实际安装载荷重算Web资源清单。"""
    manifest=json.loads(files['web/studio/manifest.json'])
    for name in manifest:
        target='web/'+name
        if target not in files:raise ValueError('Linux Web清单资源缺失：'+name)
        manifest[name]=hashlib.sha256(files[target]).hexdigest()
    files['web/studio/manifest.json']=(json.dumps(manifest,indent=2)+'\n').encode()


def build(output: Path,release_version: str,notes: str,root: Path=ROOT):
    version(release_version)
    if output.exists():raise FileExistsError('禁止复用Linux发布暂存目录：'+str(output))
    dependency=validate_dependencies(json.loads((root/'scripts/h3-linux-dependencies.json').read_text(encoding='utf-8')))
    from scripts.shot_dependencies import load_manifest as load_shot_manifest,client_manifest
    shot=load_shot_manifest(root)
    if (root/'web/shot-model-manifest.js').read_bytes()!=client_manifest(shot):
        raise ValueError('Linux镜头客户端清单与依赖不一致，请先同步')
    tracked=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard'],cwd=root,text=True).splitlines()
    files={}
    for name in tracked:
        if not name.startswith(('app/','web/','comfy_extensions/','third_party/','tools/image_background/','scripts/')):continue
        if name.startswith('scripts/') and not (name.endswith('.json') or name in {
            'scripts/clone_model_download.py','scripts/validate_h3_dependencies.py','scripts/installer/check_h3_release.py',
            'scripts/build_h3_dependencies.py','scripts/build_linux_dependencies.py','scripts/shot_dependencies.py',
            'scripts/audit_node_parity.py','scripts/prepare_cluster_image.py'}):continue
        if not managed_path(name):continue
        path=root/name
        if path.is_symlink() or not path.is_file():continue
        files[name]=path.read_bytes()
    prompt_source = root / 'desktop-workbench/src-tauri/prompts'
    for name in H3_PROMPTS:
        path = prompt_source / Path(name).name
        if path.is_file():
            files[name] = path.read_bytes()
    for path in (root/'deploy/compute-node/runtime').iterdir():
        name='deployment/'+path.name
        if path.is_file() and managed_path(name):files[name]=path.read_bytes()
    # 完整自用节点保留图片与各加速档模型，不能复用视频公开版的精简清单。
    full_models=root/'deploy/compute-node/full-models.json'
    if full_models.is_file():files['deployment/models.json']=full_models.read_bytes()
    for name in ['gateway.cjs','platform-origin.cjs','start-node.sh']:
        files['deployment/'+name]=(root/'deploy/compute-node'/name).read_bytes()
    files['linux-version.json']=(json.dumps({'version':release_version,'platform':'linux_x86_64','updater_protocol':1})+'\n').encode()
    # 每个Linux发行版都刷新入口缓存；旧页面自动重连后必须加载新版更新交互。
    document=files['web/index.html'].decode('utf-8')
    for asset in ('desktop-bridge.js','desktop-browser.css'):
        document,count=re.subn(r'(/assets/'+re.escape(asset)+r')\?[^"<>]+',
                              lambda match:match[1]+'?v=linux-'+release_version,document)
        if count!=1:raise ValueError('Linux页面缺少唯一可更新入口：'+asset)
    files['web/index.html']=document.encode('utf-8')
    refresh_web_manifest(files)
    if not REQUIRED.issubset(files):raise ValueError('完整Linux升级包缺失：'+str(REQUIRED-files.keys()))
    for name,data in files.items():
        if not managed_path(name) or len(data)>32*1024**2:raise ValueError('应用包包含非应用文件：'+name)
        if name.endswith('.py'):compile(data,name,'exec')
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
    hashes={name:hashlib.sha256(data).hexdigest() for name,data in sorted(files.items())}
    receipt={'schema':1,'version':release_version,'platform':'linux_x86_64','source_commit':commit,'updater_protocol':1,
             'dependency_version':dependency['version'],'files':hashes}
    output.mkdir(parents=True)
    target=output/f'minimax-server-linux-{release_version}.zip'
    with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for name,data in sorted(files.items()):archive.writestr(name,data)
        archive.writestr('linux-release.json',json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    manifest={'schema':1,'platform':'linux_x86_64','channel':'linux','version':release_version,'updater_protocol':1,'edition':'full','python':'3.12',
              'notes':notes,'asset':{'name':target.name,'url':'https://modelscope.cn'+REPO_PATH+f'updates/linux/releases/{release_version}/{target.name}',
                                   'size':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}}
    validate_manifest(manifest);UpdateEngine(output/'validation-root').inspect_archive(target,manifest)
    # 校验器临时状态不是发布产物。
    import shutil
    shutil.rmtree(output/'validation-root')
    # 魔塔Git仓库会规范化文本换行；发布清单固定UTF-8/LF以便逐字节公开校验。
    (output/'latest.json').write_bytes((json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode('utf-8'))
    (output/'linux-build-receipt.json').write_bytes((json.dumps(receipt,ensure_ascii=False,indent=2)+'\n').encode('utf-8'))
    print(json.dumps({'version':release_version,'files':len(files),'bytes':target.stat().st_size,'sha256':manifest['asset']['sha256']}))
    return manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);parser.add_argument('--version',required=True)
    parser.add_argument('--notes',default='Linux服务器独立更新：自动检测、完整升级、空闲重启和失败恢复。')
    args=parser.parse_args();build(args.output.resolve(),args.version,args.notes)
