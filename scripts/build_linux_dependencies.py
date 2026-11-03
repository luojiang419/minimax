"""由build_h3_dependencies.py --linux从已验收Linux环境生成独立完整快照。"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
from importlib import metadata
from pathlib import Path

from scripts.build_h3_dependencies import CORE_DIRS, make_archive, tree


def build(output: Path, manifest: Path, version: str, repo: str, comfy: Path, site: Path | None=None):
    if sys.platform!='linux' or platform.machine() not in {'x86_64','amd64'}:
        raise RuntimeError('Linux依赖包必须在已验证的Linux x86_64节点构建')
    site=site or Path(next(iter(metadata.distributions())).locate_file('')).resolve()
    nodes={}
    profile_file = Path(__file__).resolve().parents[1]/'scripts/openjutsu-runtime.json'
    profile = json.loads(profile_file.read_text()) if profile_file.is_file() and (comfy/'custom_nodes/comfyui-h3-oneclick-swap').is_dir() else {}
    names = list(dict.fromkeys(['H3-Optimizations','ComfyUI-GGUF','ComfyUI-KJNodes','minimax_clone_depth_control',
                 'minimax_canvas_loader','minimax_unbounded_scheduler','h3_generation_diagnostics',
                 *(['minimax_fasth3_vsa','minimax_external_models'] if profile else []), *profile.get('nodes',[])]))
    for name in names:
        folder=comfy/'custom_nodes'/name
        if not (folder/'__init__.py').is_file():raise ValueError('缺少完整Linux节点：'+name)
        nodes.update(tree(folder,'custom_nodes/'+name))
    backend={}
    for name in CORE_DIRS:
        folder=comfy/name
        if folder.is_dir():backend.update(tree(folder,'comfy/'+name))
    for path in comfy.iterdir():
        if path.is_file() and (path.suffix in {'.py','.toml'} or path.name in {'LICENSE','requirements.txt','README.md'}):
            backend['comfy/'+path.name]=path
    packages={}
    package_names = ['comfy-kitchen','comfy-aimdo','blake3','simpleeval','gguf']
    if profile:package_names += ['numkong','rtree','albumentationsx','albucore','stringzilla']
    for name in package_names:
        dist=metadata.distribution(name);packages[name]=dist.version
        distribution_site=Path(os.path.abspath(dist.locate_file('')))
        for item in dist.files or []:
            # 受管环境通过符号链接复用已验证包，记录安装位置而非链接目标的位置。
            path=Path(os.path.abspath(dist.locate_file(item)))
            if path.is_file() and path.is_relative_to(distribution_site) and '__pycache__' not in path.parts and path.suffix not in {'.pyc','.pyo'}:
                backend['python/'+path.relative_to(distribution_site).as_posix()]=path
    # 节点仓库不得夹带模型或下载缓存。
    for name,path in {**nodes,**backend}.items():
        if path.suffix.lower() in {'.safetensors','.gguf','.pth','.pt','.ckpt','.onnx','.zip','.whl','.pyd','.dll','.exe'}:
            raise ValueError('依赖快照夹带模型/缓存：'+name)
    match=re.search(r'__version__\s*=\s*[\'"]([^\'"]+)',(comfy/'comfyui_version.py').read_text(encoding='utf-8'))
    if not match:raise ValueError('无法确认ComfyUI版本')
    output.mkdir(parents=True,exist_ok=True)
    spec={'schema':1,'version':version,'platform':'linux_x86_64','python':f'{sys.version_info.major}.{sys.version_info.minor}',
          'comfy_version':match[1],'backend_revision':'linux-managed-'+version,'features':['h3','qwen-image-2.1'],
          'packages':packages,'nodes':make_archive(output,'h3-nodes-linux.zip',nodes,version,repo),
          'backend':make_archive(output,'h3-backend-linux.zip',backend,version,repo)}
    if profile:
        spec.update(python_overlay=f'outputs/runtime/openjutsu-linux/{version}/site-packages',
                    launch_args=profile.get('launch_args',[]),features=['h3','qwen-image-2.1','fasth3-vsa','openjutsu','sam3.1'])
        spec['packages']['torch'] = metadata.version('torch')
    manifest.write_text(json.dumps(spec,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return spec
