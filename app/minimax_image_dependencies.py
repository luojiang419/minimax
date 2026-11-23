"""MiniMax图片依赖：绑定完整H3快照，按需校验魔搭版本化兼容包。"""
import hashlib,json,tempfile
from pathlib import Path
from .clone_depth_runtime import download_verified,safe_extract
from .process_lock import InterProcessLock
MANIFEST='scripts/minimax-image-dependencies.json'

def load(root):
    root=Path(root);data=json.loads((root/MANIFEST).read_text(encoding='utf-8'))
    base=root/'scripts/h3-dependencies.json'
    if data.get('schema')!=1 or data.get('feature')!='minimax-image':raise ValueError('MiniMax图片依赖清单无效')
    if hashlib.sha256(base.read_bytes()).hexdigest()!=data['base_manifest_sha256']:raise ValueError('MiniMax图片依赖与完整H3清单不匹配')
    spec=data['archive'];prefix=f'https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/h3-deps/{data["version"]}/'
    if not spec.get('files') or not spec['urls'][0].startswith(prefix):raise ValueError('MiniMax图片依赖必须来自固定版本魔搭目录')
    base_data=json.loads(base.read_text(encoding='utf-8'))
    expected=dict(base_data['backend']['files']);expected.update({'comfy/'+k:v for k,v in spec['files'].items() if k.endswith('.py')})
    if data.get('complete_backend_files')!=expected or data.get('complete_node_files')!=base_data['nodes']['files']:raise ValueError('MiniMax图片依赖必须描述完整累计快照')
    return data

def cached(root,emit=lambda *_:None):
    data=load(root);spec=data['archive'];target=Path(root)/'outputs/runtime/minimax-image'/data['version']/'image-core.zip'
    with InterProcessLock(target.with_suffix('.lock'),3600):
        return download_verified(spec['urls'],target,spec,emit)

def installed(root,comfy):
    try:
        data=load(root)
        return all((Path(comfy)/name).is_file() and hashlib.sha256((Path(comfy)/name).read_bytes()).hexdigest()==sha for name,sha in data['archive']['files'].items())
    except (OSError,ValueError,KeyError):return False

def install(root,comfy):
    root=Path(root);comfy=Path(comfy)
    if installed(root,comfy):return False
    archive=cached(root);data=load(root)
    with InterProcessLock(root/'outputs/runtime/minimax-image-install.lock',3600):
        if installed(root,comfy):return False
        with tempfile.TemporaryDirectory(dir=archive.parent,prefix='extract-') as temp:
            folder=Path(temp);safe_extract(archive,folder,lambda *_:None,lambda:False)
            from .h3_dependencies import _copy_verified
            _copy_verified(folder,comfy,list(data['archive']['files'].items()))
    return True

def cache_base(root,comfy,emit=lambda *_:None):
    emit(0,'正在检查已有运行环境，已安装依赖不会重复下载')
    with InterProcessLock(Path(root)/'outputs/runtime/h3-dependencies.lock',3600):
        return _cache_base(root,comfy,emit)

def _cache_base(root,comfy,emit=lambda *_:None):
    from .h3_dependencies import load_manifest,_valid_tree,backend_python_path
    data=load_manifest(Path(root));overlay=backend_python_path(Path(root),data)
    nodes={**data['nodes'],'files':{name:sha for name,sha in data['nodes']['files'].items() if not name.startswith('custom_nodes/minimax_fasth3_vsa/')}}
    needs={'nodes':not _valid_tree(Path(comfy),nodes), 'backend':not _valid_tree(Path(comfy),data['backend'],'comfy/') or not (overlay and _valid_tree(overlay,data['backend'],'python/'))}
    for key,needed in needs.items():
        if needed:
            spec=data[key];target=Path(root)/'outputs/runtime/h3-downloads'/data['version']/(key+'.zip')
            with InterProcessLock(target.with_suffix('.download.lock'),3600):download_verified(spec['urls'],target,spec,emit)
